"""ΎληΜου – εφαρμογή web για φροντιστήρια.

Ανεβάζεις την ύλη, επιλέγεις ενότητες και παράγεις σημειώσεις, ύλη διαγωνίσματος,
διαγωνίσματα (με εκδοχές Α/Β) και λύσεις. Εκκίνηση:  python app.py
"""
import json
import os
import re
import uuid
from datetime import date

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template, request,
                   send_file, url_for)
from markupsafe import Markup

import ai
import auth
import backup
import security
import catalog
import school
import generator as gen
import glossa
import parsing
import render
from db import BASE_DIR, DATA_DIR, close_db, get_db, get_settings, init_db, save_settings

UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 60 * 1024 * 1024
app.teardown_appcontext(close_db)

KIND_LABELS = {
    "notes": "Σημειώσεις",
    "syllabus": "Ύλη διαγωνίσματος",
    "exam": "Διαγώνισμα",
    "answers": "Απαντήσεις",
}


@app.template_filter("md")
def md_filter(text):
    return Markup(render.to_html(text))


@app.template_filter("mdi")
def md_inline_filter(text):
    """Markdown μίας γραμμής (π.χ. επιλογές πολλαπλής) με τύπους."""
    return Markup(render.inline_html(str(text or "")))


@app.context_processor
def inject_globals():
    s = get_settings()
    return {"KIND_LABELS": KIND_LABELS, "QTYPES": gen.QTYPES, "settings": s,
            "FIELDS": catalog.FIELDS, "provider": ai.provider_name(s),
            "ai_list": [(p, ai.PROVIDERS[p]) for p in ai.chain(s)]}


def one(sql, *args):
    row = get_db().execute(sql, args).fetchone()
    if row is None:
        abort(404)
    return row


def ordered_sections(subject_id, ids=None):
    """Ενότητες ύλης (χωρίς τα θέματα εξετάσεων), με το όνομα του αρχείου προέλευσης."""
    db = get_db()
    rows = db.execute("""SELECT s.*, COALESCE(m.filename, '') AS source FROM sections s
                         LEFT JOIN materials m ON m.id = s.material_id
                         WHERE s.subject_id=? AND COALESCE(m.kind, 'ύλη') <> 'θέματα'
                         ORDER BY s.ord, s.id""", (subject_id,)).fetchall()
    if ids is not None:
        ids = {int(i) for i in ids}
        rows = [r for r in rows if r["id"] in ids]
    return rows


# ------------------------------------------------------------------ μαθήματα
def own_class_or_403(cid):
    c = one("SELECT * FROM classes WHERE id=?", cid)
    if c["teacher_id"] != g.user["id"] and not g.user["is_admin"]:
        abort(403)
    return c


@app.route("/")
def index():
    if g.user["role"] == "student":
        return redirect(url_for("school.student_home"))
    if g.user["role"] == "parent":
        return redirect(url_for("school.parent_home"))
    db = get_db()
    my_subjects = {r["subject_id"] for r in
                   db.execute("SELECT subject_id FROM teacher_subjects WHERE teacher_id=?", (g.user["id"],))}
    my_classes = db.execute("""SELECT c.*, s.name AS subject_name,
                                  (SELECT COUNT(*) FROM enrollments e WHERE e.class_id=c.id) AS n_students
                               FROM classes c JOIN subjects s ON s.id=c.subject_id
                               WHERE c.teacher_id=? ORDER BY s.name, c.name""", (g.user["id"],)).fetchall()
    subjects = db.execute("""
        SELECT s.*, (SELECT COUNT(*) FROM sections WHERE subject_id=s.id) AS n_sections,
               (SELECT COUNT(*) FROM documents WHERE subject_id=s.id) AS n_docs,
               (SELECT COUNT(*) FROM questions WHERE subject_id=s.id) AS n_questions
        FROM subjects s ORDER BY s.name""").fetchall()
    by_slug = {s["slug"]: s for s in subjects if s["slug"]}
    fields = []
    for key in catalog.FIELD_ORDER:
        items = [(by_slug[slug], info) for slug, info in catalog.SUBJECTS.items()
                 if key in info["fields"] and slug in by_slug]
        fields.append((key, catalog.FIELDS[key], items))
    others = [s for s in subjects if not s["slug"]]
    mine = [s for s in subjects if s["id"] in my_subjects]
    return render_template("index.html", fields=fields, others=others, mine=mine, my_subjects=my_subjects,
                           my_classes=my_classes)


@app.post("/subject/<int:sid>/mine")
def toggle_mine(sid):
    db = get_db()
    one("SELECT id FROM subjects WHERE id=?", sid)
    if db.execute("SELECT 1 FROM teacher_subjects WHERE teacher_id=? AND subject_id=?", (g.user["id"], sid)).fetchone():
        db.execute("DELETE FROM teacher_subjects WHERE teacher_id=? AND subject_id=?", (g.user["id"], sid))
    else:
        db.execute("INSERT INTO teacher_subjects(teacher_id, subject_id) VALUES (?,?)", (g.user["id"], sid))
    db.commit()
    return redirect(request.referrer or url_for("index"))


@app.post("/subjects")
def create_subject():
    name = request.form.get("name", "").strip()
    if not name:
        flash("Δώσε όνομα μαθήματος.", "error")
        return redirect(url_for("index"))
    db = get_db()
    cur = db.execute("INSERT INTO subjects(name, grade) VALUES (?, ?)",
                     (name, request.form.get("grade", "").strip()))
    db.commit()
    return redirect(url_for("subject", sid=cur.lastrowid))


@app.post("/subject/<int:sid>/delete")
def delete_subject(sid):
    db = get_db()
    if one("SELECT slug FROM subjects WHERE id=?", sid)["slug"]:
        flash("Τα πανελλαδικά μαθήματα δεν διαγράφονται. Μπορείς να διαγράψεις την ύλη τους.", "error")
        return redirect(url_for("subject", sid=sid))
    db.execute("DELETE FROM subjects WHERE id=?", (sid,))
    db.commit()
    flash("Το μάθημα διαγράφηκε.", "ok")
    return redirect(url_for("index"))


@app.route("/subject/<int:sid>")
def subject(sid):
    db = get_db()
    subj = one("SELECT * FROM subjects WHERE id=?", sid)
    classes = db.execute("""SELECT c.*, (SELECT COUNT(*) FROM enrollments e WHERE e.class_id=c.id) AS n_students
                            FROM classes c WHERE subject_id=? AND teacher_id=? ORDER BY name""",
                         (sid, g.user["id"])).fetchall()
    class_id = request.args.get("class_id", type=int)
    if class_id and not any(c["id"] == class_id for c in classes):
        class_id = None
    mine = db.execute("SELECT 1 FROM teacher_subjects WHERE teacher_id=? AND subject_id=?",
                      (g.user["id"], sid)).fetchone() is not None
    taught = set()
    if class_id:
        taught = {r["section_id"] for r in
                  db.execute("SELECT section_id FROM class_taught WHERE class_id=?", (class_id,))}
    sections = ordered_sections(sid)
    materials = db.execute("""SELECT m.*, (SELECT COUNT(*) FROM sections WHERE material_id=m.id) AS n
                              FROM materials m WHERE subject_id=? AND kind <> 'θέματα' ORDER BY id""",
                           (sid,)).fetchall()
    n_past = db.execute("SELECT COUNT(*) FROM materials WHERE subject_id=? AND kind='θέματα'", (sid,)).fetchone()[0]
    docs = db.execute("""SELECT d.*, c.name AS class_name FROM documents d
                         LEFT JOIN classes c ON c.id=d.class_id
                         WHERE d.subject_id=? ORDER BY d.id DESC LIMIT 40""", (sid,)).fetchall()
    n_bank = db.execute("SELECT COUNT(*) FROM questions WHERE subject_id=?", (sid,)).fetchone()[0]
    return render_template("subject.html", subject=subj, sections=sections, classes=classes,
                           class_id=class_id, taught=taught, materials=materials, docs=docs,
                           n_bank=n_bank, n_past=n_past, structures=gen.STRUCTURES, note_styles=gen.NOTE_STYLES,
                           fields=catalog.fields_of(subj["slug"]), info=catalog.SUBJECTS.get(subj["slug"]),
                           today=date.today().strftime("%d/%m/%Y"), mine=mine)


# ------------------------------------------------------------------ ύλη
def import_material(db, sid, filename, kind, parts):
    """Αποθηκεύει ένα αρχείο και τις ενότητές του. Επιστρέφει το id του."""
    next_ord = db.execute("SELECT COALESCE(MAX(ord), 0) + 1 FROM sections WHERE subject_id=?", (sid,)).fetchone()[0]
    mid = db.execute("INSERT INTO materials(subject_id, filename, kind) VALUES (?, ?, ?)",
                     (sid, filename, kind)).lastrowid
    for p in parts:
        db.execute("""INSERT INTO sections(subject_id, material_id, code, title, content, level, ord)
                      VALUES (?,?,?,?,?,?,?)""",
                   (sid, mid, p["code"], p["title"], p["content"], p["level"], next_ord))
        next_ord += 1
    return mid


@app.post("/subject/<int:sid>/upload")
def upload(sid):
    one("SELECT id FROM subjects WHERE id=?", sid)
    db = get_db()
    kind = "θέματα" if request.form.get("kind") == "θέματα" else "ύλη"
    files = [f for f in request.files.getlist("files") if f and f.filename]
    if not files:
        flash("Δεν επιλέχθηκε αρχείο.", "error")
        return redirect(url_for("subject", sid=sid))
    total, nfiles = 0, 0
    for f in files:
        ext = os.path.splitext(f.filename)[1].lower()
        if ext not in (".pdf", ".docx", ".txt", ".md"):
            flash(f"Παραλείφθηκε το {f.filename}: μη υποστηριζόμενος τύπος.", "error")
            continue
        path = os.path.join(UPLOAD_DIR, f"{uuid.uuid4().hex}{ext}")
        f.save(path)
        try:
            parts = (parsing.parse_exam(path, f.filename) if kind == "θέματα"
                     else parsing.parse_file(path, f.filename))
        except Exception as e:  # noqa: BLE001
            flash(f"Σφάλμα ανάγνωσης {f.filename}: {e}", "error")
            continue
        if not parts or not any(len(p["content"]) > 50 for p in parts):
            flash(f"Δεν βρέθηκε κείμενο στο {f.filename} (ίσως είναι σκαναρισμένο PDF).", "error")
            continue
        import_material(db, sid, f.filename, kind, parts)
        total += len(parts)
        nfiles += 1
    db.commit()
    if kind == "θέματα" and nfiles:
        flash(f"Προστέθηκαν {nfiles} αρχεία θεμάτων.", "ok")
        return redirect(url_for("past_exams", sid=sid))
    if total:
        flash(f"Προστέθηκαν {total} ενότητες. Έλεγξε τους τίτλους και διόρθωσέ τους αν χρειάζεται.", "ok")
    return redirect(url_for("subject", sid=sid))


# ------------------------------------------------------------------ θέματα εξετάσεων
def past_exam_rows(sid):
    return get_db().execute("""SELECT s.id, s.code AS year, s.title, s.content, m.filename, m.id AS mid
                               FROM sections s JOIN materials m ON m.id = s.material_id
                               WHERE s.subject_id=? AND m.kind='θέματα'
                               ORDER BY s.code DESC, m.filename DESC""", (sid,)).fetchall()


@app.route("/subject/<int:sid>/past")
def past_exams(sid):
    subj = one("SELECT * FROM subjects WHERE id=?", sid)
    q = request.args.get("q", "").strip()
    rows = past_exam_rows(sid)
    hits = []
    for r in rows:
        snippet = ""
        if q:
            pos = glossa.norm(r["content"]).find(glossa.norm(q))
            if pos < 0:
                continue
            start = max(0, pos - 90)
            snippet = ("…" if start else "") + r["content"][start:pos + len(q) + 120].replace("\n", " ") + "…"
        hits.append((r, snippet))
    years = {}
    for r, sn in hits:
        years.setdefault(r["year"] or "—", []).append((r, sn))
    return render_template("past.html", subject=subj, years=years, q=q, total=len(rows), found=len(hits))


@app.route("/past/<int:secid>")
def past_exam(secid):
    r = one("""SELECT s.*, m.filename, m.kind FROM sections s JOIN materials m ON m.id = s.material_id
               WHERE s.id=?""", secid)
    return render_template("past_view.html", r=r, subject=one("SELECT * FROM subjects WHERE id=?", r["subject_id"]),
                           q=request.args.get("q", ""))


@app.post("/subject/<int:sid>/section/add")
def add_section(sid):
    one("SELECT id FROM subjects WHERE id=?", sid)
    db = get_db()
    title = request.form.get("title", "").strip()
    content = request.form.get("content", "").strip()
    if not title or not content:
        flash("Χρειάζονται τίτλος και κείμενο.", "error")
        return redirect(url_for("subject", sid=sid))
    nxt = db.execute("SELECT COALESCE(MAX(ord),0)+1 FROM sections WHERE subject_id=?", (sid,)).fetchone()[0]
    db.execute("INSERT INTO sections(subject_id, code, title, content, level, ord) VALUES (?,?,?,?,?,?)",
               (sid, request.form.get("code", "").strip(), title, content,
                request.form.get("level", 1, type=int), nxt))
    db.commit()
    flash("Η ενότητα προστέθηκε.", "ok")
    return redirect(url_for("subject", sid=sid))


@app.route("/section/<int:secid>/edit", methods=["GET", "POST"])
def edit_section(secid):
    sec = one("SELECT * FROM sections WHERE id=?", secid)
    if request.method == "POST":
        db = get_db()
        db.execute("UPDATE sections SET code=?, title=?, level=?, content=? WHERE id=?",
                   (request.form.get("code", "").strip(), request.form.get("title", "").strip() or sec["title"],
                    request.form.get("level", 1, type=int), request.form.get("content", ""), secid))
        db.commit()
        flash("Η ενότητα αποθηκεύτηκε.", "ok")
        return redirect(url_for("subject", sid=sec["subject_id"]))
    return render_template("section_edit.html", sec=sec,
                           subject=one("SELECT * FROM subjects WHERE id=?", sec["subject_id"]))


@app.post("/section/<int:secid>/merge-up")
def merge_section(secid):
    """Συγχώνευση ενότητας με την προηγούμενη (για λάθος εντοπισμένους τίτλους)."""
    db = get_db()
    sec = one("SELECT * FROM sections WHERE id=?", secid)
    prev = db.execute("""SELECT * FROM sections WHERE subject_id=? AND (ord < ? OR (ord = ? AND id < ?))
                         ORDER BY ord DESC, id DESC LIMIT 1""",
                      (sec["subject_id"], sec["ord"], sec["ord"], sec["id"])).fetchone()
    if prev:
        merged = f"{prev['content']}\n\n{sec['code']} {sec['title']}\n{sec['content']}".strip()
        db.execute("UPDATE sections SET content=? WHERE id=?", (merged, prev["id"]))
        db.execute("DELETE FROM sections WHERE id=?", (secid,))
        db.commit()
    return redirect(url_for("subject", sid=sec["subject_id"]))


@app.post("/section/<int:secid>/delete")
def delete_section(secid):
    sec = one("SELECT * FROM sections WHERE id=?", secid)
    db = get_db()
    db.execute("DELETE FROM sections WHERE id=?", (secid,))
    db.commit()
    return redirect(url_for("subject", sid=sec["subject_id"]))


@app.post("/material/<int:mid>/delete")
def delete_material(mid):
    m = one("SELECT * FROM materials WHERE id=?", mid)
    db = get_db()
    db.execute("DELETE FROM materials WHERE id=?", (mid,))
    db.commit()
    flash(f"Διαγράφηκε το «{m['filename']}».", "ok")
    if m["kind"] == "θέματα":
        return redirect(url_for("past_exams", sid=m["subject_id"]))
    return redirect(url_for("subject", sid=m["subject_id"]))


# ------------------------------------------------------------------ τμήματα
@app.post("/subject/<int:sid>/class")
def add_class(sid):
    name = request.form.get("name", "").strip()
    if name:
        db = get_db()
        cid = db.execute("INSERT INTO classes(subject_id, name, teacher_id) VALUES (?, ?, ?)",
                         (sid, name, g.user["id"])).lastrowid
        db.execute("INSERT OR IGNORE INTO teacher_subjects(teacher_id, subject_id) VALUES (?,?)", (g.user["id"], sid))
        db.commit()
        flash(f"Το τμήμα «{name}» δημιουργήθηκε. Πρόσθεσε τώρα μαθητές.", "ok")
        return redirect(url_for("school.class_page", cid=cid))
    return redirect(url_for("subject", sid=sid))


@app.post("/class/<int:cid>/delete")
def delete_class(cid):
    c = own_class_or_403(cid)
    db = get_db()
    db.execute("DELETE FROM classes WHERE id=?", (cid,))
    db.commit()
    return redirect(url_for("subject", sid=c["subject_id"]))


# ------------------------------------------------------------------ παραγωγή
@app.post("/subject/<int:sid>/action")
def action(sid):
    db = get_db()
    subj = one("SELECT * FROM subjects WHERE id=?", sid)
    ids = request.form.getlist("section_ids")
    act = request.form.get("action")
    class_id = request.form.get("class_id", type=int) or None
    if class_id:
        own_class_or_403(class_id)
    back = redirect(url_for("subject", sid=sid, class_id=class_id))

    if not ids:
        flash("Επίλεξε τουλάχιστον μία ενότητα.", "error")
        return back

    if act in ("mark_taught", "unmark_taught"):
        if not class_id:
            flash("Επίλεξε τμήμα για να σημειώσεις την πρόοδο ύλης.", "error")
            return back
        for i in ids:
            if act == "mark_taught":
                db.execute("INSERT OR IGNORE INTO class_taught(class_id, section_id) VALUES (?, ?)", (class_id, i))
            else:
                db.execute("DELETE FROM class_taught WHERE class_id=? AND section_id=?", (class_id, i))
        db.commit()
        flash("Η πρόοδος ύλης ενημερώθηκε.", "ok")
        return back

    settings = get_settings()
    sections = [dict(r) for r in ordered_sections(sid, ids)]
    class_name = ""
    if class_id:
        class_name = one("SELECT name FROM classes WHERE id=?", class_id)["name"]
    kind = request.form.get("kind", "notes")
    extra = request.form.get("extra", "").strip()
    prefer = request.form.get("ai") or None
    notes = []
    group = uuid.uuid4().hex[:10]

    def save(kind_, title, content, engine, data=None):
        return db.execute("""INSERT INTO documents(subject_id, class_id, group_key, kind, title, content, engine,
                             created_by, data) VALUES (?,?,?,?,?,?,?,?,?)""",
                          (sid, class_id, group, kind_, title, content, engine, g.user["id"],
                           json.dumps(data, ensure_ascii=False) if data else None)).lastrowid

    try:
        if kind == "notes":
            style = request.form.get("note_style", "brief")
            content, engine = gen.gen_notes(settings, subj, sections, style, extra, prefer)
            doc_id = save("notes", f"{gen.NOTE_STYLES[style][0]} – {subj['name']}", content, engine)

        elif kind == "syllabus":
            content, engine = gen.gen_syllabus(settings, subj, sections, class_name,
                                               request.form.get("exam_date", ""), extra, prefer)
            doc_id = save("syllabus", f"Ύλη διαγωνίσματος – {subj['name']}", content, engine)

        elif kind == "exam":
            opts = {
                "structure": request.form.get("structure", "panellinies"),
                "difficulty": request.form.get("difficulty", "μέτρια"),
                "duration": request.form.get("duration", "").strip(),
                "exam_date": request.form.get("exam_date", "").strip(),
                "title": request.form.get("title", "").strip(),
                "extra": extra,
            }
            source = request.form.get("source", "new")
            id_list = [int(i) for i in ids]
            ph = ",".join("?" * len(id_list))
            if source == "bank":
                q = f"SELECT * FROM questions WHERE subject_id=? AND section_id IN ({ph})"
                args = [sid, *id_list]
                if class_id:
                    q += " AND id NOT IN (SELECT question_id FROM question_usage WHERE class_id=?)"
                    args.append(class_id)
                rows = db.execute(q, args).fetchall()
                exam = gen.exam_from_bank(rows, opts)
                engine = "Τράπεζα θεμάτων"
                if not exam["themes"]:
                    flash("Δεν υπάρχουν αρκετές αχρησιμοποίητες ερωτήσεις στην τράπεζα για αυτή την ύλη.", "error")
                    return back
            else:
                avoid_q = f"SELECT text FROM questions WHERE subject_id=? AND section_id IN ({ph}) ORDER BY id DESC LIMIT 40"
                avoid = [r["text"] for r in db.execute(avoid_q, [sid, *id_list])]
                past = [dict(r) for r in past_exam_rows(sid)]
                if source == "past":
                    exam, author = gen.gen_exam_from_past(settings, subj, sections, opts, past, prefer)
                else:
                    exam, author = gen.gen_exam(settings, subj, sections, opts, avoid, prefer,
                                                past=past if request.form.get("style_ref") else None)
                engine = ai.model_label(settings, author) + (" · πραγματικά θέματα" if source == "past" else "")
                # διπλός έλεγχος των λύσεων από το δεύτερο AI
                if request.form.get("review") == "1":
                    try:
                        review_md, reviewer = gen.review_exam(settings, subj, sections, exam, author)
                        if review_md:
                            notes.append(review_md)
                            engine += f" · έλεγχος: {ai.model_label(settings, reviewer)}"
                    except ai.AIError as e:
                        notes.append(f"## Έλεγχος από δεύτερο AI\n\n⚠ Ο έλεγχος δεν ολοκληρώθηκε: {e}")
                # Πληροφορική: έλεγχος του κώδικα των λύσεων με τον διερμηνέα ΓΛΩΣΣΑΣ
                if subj["slug"] == "pliroforiki":
                    notes.append(gen.check_glossa_code(settings, exam, prefer=author))
                # αποθήκευση στην τράπεζα θεμάτων
                code_map = {s["code"]: s["id"] for s in sections if s["code"]}
                for th in exam["themes"]:
                    for qd in th["questions"]:
                        sec_id = code_map.get(qd.get("section", "").strip().rstrip("."))
                        if sec_id is None and len(sections) == 1:
                            sec_id = sections[0]["id"]
                        if sec_id is None:
                            sec_id = _guess_section(qd, sections)
                        qd["id"] = db.execute(
                            """INSERT INTO questions(subject_id, section_id, qtype, difficulty, text, options,
                               answer, points) VALUES (?,?,?,?,?,?,?,?)""",
                            (sid, sec_id, qd["type"], qd["difficulty"], qd["text"],
                             "\n".join(qd["options"]), qd["answer"], qd["points"])).lastrowid

            versions = ["Α", "Β"] if request.form.get("versions") == "2" else [""]
            doc_id = None
            for k, v in enumerate(versions):
                ex = gen.make_version(exam, seed=f"{group}{k}") if v else exam
                e_id = save("exam", (opts["title"] or f"Διαγώνισμα – {subj['name']}") + (f" (Ομάδα {v})" if v else ""),
                            gen.exam_to_md(ex, subj, settings, opts, class_name, v), engine, data=ex)
                save("answers", f"Απαντήσεις – {opts['title'] or subj['name']}" + (f" (Ομάδα {v})" if v else ""),
                     gen.answers_to_md(ex, subj, opts, v, notes), engine)
                doc_id = doc_id or e_id
                if class_id:
                    for th in ex["themes"]:
                        for qd in th["questions"]:
                            if qd.get("id"):
                                db.execute("INSERT INTO question_usage(question_id, class_id, document_id) VALUES (?,?,?)",
                                           (qd["id"], class_id, e_id))
        else:
            abort(400)
    except ai.AIError as e:
        db.rollback()
        flash(str(e), "error")
        return back
    db.commit()
    return redirect(url_for("document", did=doc_id))


def _guess_section(q, sections):
    """Αντιστοιχίζει ερώτηση στην ενότητα με τις περισσότερες κοινές λέξεις."""
    words = set(re.findall(r"\w{5,}", (q["text"] + " " + q["answer"]).lower()))
    best, score = None, -1
    for s in sections:
        sw = set(re.findall(r"\w{5,}", s["content"].lower()))
        sc = len(words & sw)
        if sc > score:
            best, score = s["id"], sc
    return best


@app.route("/subject/<int:sid>/taught/<int:cid>")
def taught_json(sid, cid):
    rows = get_db().execute("SELECT section_id FROM class_taught WHERE class_id=?", (cid,)).fetchall()
    return jsonify([r["section_id"] for r in rows])


# ------------------------------------------------------------------ έγγραφα
@app.route("/document/<int:did>")
def document(did):
    db = get_db()
    doc = one("""SELECT d.*, c.name AS class_name FROM documents d LEFT JOIN classes c ON c.id=d.class_id
                 WHERE d.id=?""", did)
    related = db.execute("SELECT id, kind, title FROM documents WHERE group_key=? AND id<>? ORDER BY id",
                         (doc["group_key"], did)).fetchall() if doc["group_key"] else []
    return render_template("document.html", doc=doc, related=related,
                           subject=one("SELECT * FROM subjects WHERE id=?", doc["subject_id"]),
                           editing=request.args.get("edit") == "1")


@app.post("/document/<int:did>/edit")
def edit_document(did):
    doc = one("SELECT * FROM documents WHERE id=?", did)
    db = get_db()
    db.execute("UPDATE documents SET title=?, content=? WHERE id=?",
               (request.form.get("title", doc["title"]).strip() or doc["title"],
                request.form.get("content", doc["content"]), did))
    db.commit()
    flash("Αποθηκεύτηκε.", "ok")
    return redirect(url_for("document", did=did))


@app.route("/document/<int:did>/docx")
def document_docx(did):
    doc = one("SELECT * FROM documents WHERE id=?", did)
    buf = render.to_docx(doc["content"], get_settings().get("school_name", ""))
    name = re.sub(r'[\\/:*?"<>|]+', "_", doc["title"])[:90] + ".docx"
    return send_file(buf, as_attachment=True, download_name=name,
                     mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@app.post("/document/<int:did>/delete")
def delete_document(did):
    doc = one("SELECT * FROM documents WHERE id=?", did)
    db = get_db()
    db.execute("DELETE FROM documents WHERE id=?", (did,))
    db.commit()
    return redirect(url_for("subject", sid=doc["subject_id"]))


# ------------------------------------------------------------------ τράπεζα θεμάτων
@app.route("/subject/<int:sid>/bank")
def bank(sid):
    db = get_db()
    subj = one("SELECT * FROM subjects WHERE id=?", sid)
    section_id = request.args.get("section_id", type=int)
    qtype = request.args.get("qtype", "")
    q = """SELECT q.*, s.code AS sec_code, s.title AS sec_title,
                  (SELECT GROUP_CONCAT(DISTINCT c.name) FROM question_usage u JOIN classes c ON c.id=u.class_id
                   WHERE u.question_id=q.id) AS used_by
           FROM questions q LEFT JOIN sections s ON s.id=q.section_id WHERE q.subject_id=?"""
    args = [sid]
    if section_id:
        q += " AND q.section_id=?"
        args.append(section_id)
    if qtype:
        q += " AND q.qtype=?"
        args.append(qtype)
    q += " ORDER BY s.ord, q.id"
    return render_template("bank.html", subject=subj, questions=db.execute(q, args).fetchall(),
                           sections=ordered_sections(sid), section_id=section_id, qtype=qtype)


@app.route("/question/<int:qid>/edit", methods=["GET", "POST"])
def edit_question(qid):
    qn = one("SELECT * FROM questions WHERE id=?", qid)
    if request.method == "POST":
        db = get_db()
        db.execute("""UPDATE questions SET qtype=?, difficulty=?, text=?, options=?, answer=?, points=?,
                      section_id=? WHERE id=?""",
                   (request.form.get("qtype", qn["qtype"]), request.form.get("difficulty", ""),
                    request.form.get("text", ""), request.form.get("options", ""),
                    request.form.get("answer", ""), request.form.get("points", 0, type=int),
                    request.form.get("section_id", type=int), qid))
        db.commit()
        flash("Η ερώτηση αποθηκεύτηκε.", "ok")
        return redirect(url_for("bank", sid=qn["subject_id"]))
    return render_template("question_edit.html", q=qn, sections=ordered_sections(qn["subject_id"]),
                           subject=one("SELECT * FROM subjects WHERE id=?", qn["subject_id"]))


@app.post("/question/<int:qid>/delete")
def delete_question(qid):
    qn = one("SELECT * FROM questions WHERE id=?", qid)
    db = get_db()
    db.execute("DELETE FROM questions WHERE id=?", (qid,))
    db.commit()
    return redirect(request.referrer or url_for("bank", sid=qn["subject_id"]))


# ------------------------------------------------------------------ editor ΓΛΩΣΣΑΣ
@app.route("/glossa")
def glossa_editor():
    db = get_db()
    me = g.user["id"]
    programs = db.execute("SELECT id, title, updated FROM glossa_programs WHERE user_id=? ORDER BY updated DESC",
                          (me,)).fetchall()
    current = None
    pid = request.args.get("prog", type=int)
    if pid:
        current = db.execute("SELECT * FROM glossa_programs WHERE id=? AND user_id=?", (pid, me)).fetchone()
    pli = db.execute("SELECT id FROM subjects WHERE slug='pliroforiki'").fetchone()
    return render_template("glossa.html", programs=programs, current=current,
                           examples=glossa.EXAMPLES, pli_id=pli["id"] if pli else None)


def _code():
    data = request.get_json(silent=True) or {}
    return data, (data.get("code") or "")[:200_000]


@app.post("/glossa/run")
def glossa_run():
    data, code = _code()
    return jsonify(glossa.run(code, data.get("input", ""), trace=bool(data.get("trace", True))))


@app.post("/glossa/check")
def glossa_check():
    return jsonify(glossa.check(_code()[1]))


@app.post("/glossa/format")
def glossa_format():
    return jsonify({"code": glossa.format_source(_code()[1])})


@app.post("/glossa/wrap")
def glossa_wrap():
    return jsonify({"code": glossa.wrap_fragment(_code()[1])})


@app.post("/glossa/save")
def glossa_save():
    data, code = _code()
    db = get_db()
    title = (data.get("title") or "").strip() or "Χωρίς τίτλο"
    pid = data.get("id")
    me = g.user["id"]
    if pid and db.execute("SELECT 1 FROM glossa_programs WHERE id=? AND user_id=?", (pid, me)).fetchone():
        db.execute("UPDATE glossa_programs SET title=?, code=?, input=?, updated=CURRENT_TIMESTAMP WHERE id=?",
                   (title, code, data.get("input", ""), pid))
    else:
        pid = db.execute("INSERT INTO glossa_programs(title, code, input, user_id) VALUES (?,?,?,?)",
                         (title, code, data.get("input", ""), me)).lastrowid
    db.commit()
    return jsonify({"ok": True, "id": pid})


@app.post("/glossa/program/<int:pid>/delete")
def glossa_delete(pid):
    db = get_db()
    db.execute("DELETE FROM glossa_programs WHERE id=? AND user_id=?", (pid, g.user["id"]))
    db.commit()
    return redirect(url_for("glossa_editor"))


# ------------------------------------------------------------------ ρυθμίσεις
@app.route("/settings", methods=["GET", "POST"])
def settings_page():
    if request.method == "POST":
        values = {k: v.strip() for k, v in request.form.items() if k != "test"}
        if values.get("jaas_private_key", "").strip() == "(αποθηκευμένο)":
            values.pop("jaas_private_key")                    # δεν το ξαναστέλνουμε στη σελίδα
        for chk in ("ai_review", "notify_absence", "notify_grade", "allow_signup"):
            values[chk] = "1" if request.form.get(chk) else "0"
        save_settings(values)
        ai._model_cache.clear()
        flash("Οι ρυθμίσεις αποθηκεύτηκαν.", "ok")
        if request.form.get("test") == "1":
            s = get_settings()
            for p in ai.chain(s):
                try:
                    reply, _ = ai.ask(s, "Απάντησε μόνο με τη λέξη: Εντάξει", prefer=p,
                                      exclude=[x for x in ai.PROVIDERS if x != p])
                    flash(f"✓ {ai.model_label(s, p)}: «{reply.strip()[:40]}»", "ok")
                except ai.AIError as e:
                    flash(f"✗ {e}", "error")
            if not ai.chain(s):
                flash("Δεν έχει ρυθμιστεί κανένα AI.", "error")
        return redirect(url_for("settings_page"))
    return render_template("settings.html", providers=ai.PROVIDERS, lan_ip=school.lan_suggestion())


@app.route("/settings/models/<p>")
def settings_models(p):
    if p not in ai.PROVIDERS:
        abort(404)
    s = get_settings()
    if not ai.configured(s, p):
        return jsonify({"ok": False, "error": "Βάλε πρώτα το κλειδί και πάτα Αποθήκευση."})
    try:
        models = ai.list_models(s, p)
        return jsonify({"ok": True, "models": sorted(models), "auto": ai.pick_model(p, models)})
    except (ai.AIError, Exception) as e:  # noqa: BLE001
        return jsonify({"ok": False, "error": str(e)})


def import_seeds():
    """Εισάγει μία φορά τα πακέτα ύλης του φακέλου seed/ (π.χ. seed/pliroforiki.json)."""
    import glob
    import json
    from db import connect
    conn = connect()
    added = 0
    for path in sorted(glob.glob(os.path.join(BASE_DIR, "seed", "*.json"))):
        try:
            with open(path, encoding="utf-8") as f:
                pack = json.load(f)
        except (OSError, ValueError):
            continue
        subj = conn.execute("SELECT id FROM subjects WHERE slug=?", (pack.get("subject"),)).fetchone()
        if not subj:
            continue
        for m in pack.get("materials", []):
            key = f"seed:{pack['subject']}:{m['filename']}"
            if conn.execute("SELECT 1 FROM settings WHERE key=?", (key,)).fetchone():
                continue
            import_material(conn, subj["id"], m["filename"], m.get("kind", "ύλη"), m["sections"])
            conn.execute("INSERT INTO settings(key, value) VALUES (?, '1')", (key,))
            added += 1
    conn.commit()
    conn.close()
    if added:
        print(f"  Εισήχθησαν {added} αρχεία ύλης/θεμάτων από τον φάκελο seed/.")


init_db()
import_seeds()


def _secret_key():
    """Μόνιμο τυχαίο μυστικό κλειδί για τις συνεδρίες (αποθηκεύεται στη βάση)."""
    import secrets
    from db import connect
    if os.environ.get("YLIMOU_SECRET"):
        return os.environ["YLIMOU_SECRET"]
    conn = connect()
    row = conn.execute("SELECT value FROM settings WHERE key='secret_key'").fetchone()
    if not row:
        key = secrets.token_hex(32)
        conn.execute("INSERT INTO settings(key, value) VALUES ('secret_key', ?)", (key,))
        conn.commit()
    else:
        key = row["value"]
    conn.close()
    return key


app.secret_key = _secret_key()
security.init_app(app)
auth.init_app(app)
school.init_app(app)
import quiz  # noqa: E402
quiz.init_app(app)
import comms  # noqa: E402
comms.init_app(app)
import finance  # noqa: E402
finance.init_app(app)
import webpush  # noqa: E402
webpush.init_app(app)
import cal  # noqa: E402
cal.init_app(app)
import privacy  # noqa: E402
privacy.init_app(app)
import importer  # noqa: E402
importer.init_app(app)
import sysdiag  # noqa: E402
sysdiag.init_app(app)
import practice  # noqa: E402
practice.init_app(app)
import reports  # noqa: E402
reports.init_app(app)
import omr  # noqa: E402
omr.init_app(app)
import meet  # noqa: E402
meet.init_app(app)
backup.start_scheduler()


# ------------------------------------------------------------------ αντίγραφα ασφαλείας (διαχειριστής)
@app.route("/admin/backups")
def backups_page():
    return render_template("backups.html", backups=backup.list_backups(), data_dir=DATA_DIR)


@app.post("/admin/backups/now")
def backup_now():
    path = backup.make_backup("manual")
    flash(f"Δημιουργήθηκε αντίγραφο: {os.path.basename(path)}", "ok")
    return redirect(url_for("backups_page"))


@app.route("/admin/backups/full")
def backup_full():
    path = backup.full_archive()
    return send_file(path, as_attachment=True, download_name=os.path.basename(path))


@app.route("/admin/backups/file/<name>")
def backup_file(name):
    if not re.fullmatch(r"ylimou-[\w-]+\.db", name):
        abort(404)
    path = os.path.join(backup.BACKUP_DIR, name)
    if not os.path.exists(path):
        abort(404)
    return send_file(path, as_attachment=True, download_name=name)

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    host = os.environ.get("YLIMOU_HOST", "127.0.0.1")     # 0.0.0.0 = πρόσβαση από άλλες συσκευές του δικτύου
    print("\n  ΎληΜου τρέχει στο  http://127.0.0.1:%d" % port)
    if host == "0.0.0.0":
        ip = school.lan_ip()
        if ip:
            print("  Από κινητά/υπολογιστές στο ίδιο Wi-Fi:  http://%s:%d" % (ip, port))
            print("  (βάλε αυτή τη διεύθυνση στις Ρυθμίσεις → «Δημόσια διεύθυνση» για τα QR)")
    print("  Για τερματισμό: Ctrl+C\n")
    if os.environ.get("YLIMOU_DEBUG") == "1":
        app.run(debug=True, host=host, port=port)
    else:
        try:
            from waitress import serve          # σταθερός server για πολλούς χρήστες
            serve(app, host=host, port=port, threads=8)
        except ImportError:
            app.run(host=host, port=port, threaded=True)

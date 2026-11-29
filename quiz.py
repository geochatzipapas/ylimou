"""Online τεστ με αυτόματη διόρθωση.

- Ο καθηγητής φτιάχνει τεστ από ένα διαγώνισμα που δημιουργήθηκε ή από την τράπεζα θεμάτων.
- Σωστό/Λάθος και πολλαπλής επιλογής διορθώνονται αμέσως.
- Ερωτήσεις προγραμματισμού σε ΓΛΩΣΣΑ διορθώνονται αυτόματα: το πρόγραμμα του μαθητή τρέχει με τις τιμές
  ελέγχου και η έξοδός του συγκρίνεται με την έξοδο της λύσης του καθηγητή.
- Οι υπόλοιπες ερωτήσεις (ανάπτυξης κ.λπ.) βαθμολογούνται από τον καθηγητή (με προαιρετική πρόταση από AI).
"""
import json
import random
import re
from datetime import datetime, timedelta

from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

import ai
import generator as gen
import glossa
import qtypes
from db import get_db, get_settings
from school import class_students, fmt_grade, notify, own_class, q1, save_grade

bp = Blueprint("quiz", __name__)
GRACE = timedelta(seconds=45)          # περιθώριο για αργή σύνδεση στην υποβολή
CODE_RE = re.compile(r"```[^\n]*\n(.*?)```", re.S)
AUTO_TYPES = ("tf", "mc")
LIST_TYPES = ("fill", "match")          # απαντήσεις με πολλά πεδία (ένα ανά κενό / ανά στοιχείο)


def db():
    return get_db()


def now():
    return datetime.now().replace(microsecond=0)


def parse_dt(v):
    if not v:
        return None
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(v, fmt)
        except ValueError:
            pass
    return None


def fmt_dt(v):
    d = parse_dt(v) if isinstance(v, str) else v
    return d.strftime("%d/%m %H:%M") if d else "—"


# ------------------------------------------------------------------ ερωτήσεις
def tf_key(answer):
    a = glossa.norm(answer or "").strip()
    if a.startswith(("ΣΩΣΤ", "Σ ", "Σ.", "ΑΛΗΘ")) or a == "Σ":
        return "Σ"
    if a.startswith(("ΛΑΘ", "Λ ", "Λ.", "ΨΕΥΔ")) or a == "Λ":
        return "Λ"
    return None


def mc_key(q):
    a = (q.get("answer") or "").strip().strip("().").lower()
    if len(a) == 1:
        idx = gen.GREEK_LETTERS.find(a) if a in gen.GREEK_LETTERS else "abcdefgh".find(a)
        if 0 <= idx < len(q["options"]):
            return idx
    correct = gen._mc_correct_text(q)
    if correct is None:
        return None
    for i, o in enumerate(q["options"]):
        if o.strip() == correct.strip():
            return i
    return None


def reference_code(q):
    for block in CODE_RE.findall(q.get("answer") or ""):
        if re.search(r"^\s*ΠΡΟΓΡΑΜΜΑ\b", block, re.M):
            return block
    return None


def build_questions(exam, is_pli):
    """Από τη δομή διαγωνίσματος (themes → questions) σε λίστα ερωτήσεων τεστ."""
    out = []
    for i, th in enumerate(exam.get("themes", [])):
        L = gen._theme_letter(th, i)
        for j, q in enumerate(th.get("questions", []), 1):
            item = {"label": f"{L}{j}", "theme": th.get("name", ""), "type": q.get("type", "short"),
                    "text": q.get("text", ""), "options": q.get("options") or [], "answer": q.get("answer", ""),
                    "points": float(q.get("points") or 0), "tests": [], "code": False,
                    "section": str(q.get("section") or "")}
            if item["type"] == "tf":
                item["key"] = tf_key(item["answer"])
            elif item["type"] == "mc":
                item["key"] = mc_key(item)
            if is_pli and item["type"] in ("exercise", "open", "short") and reference_code(item):
                item["code"] = True
            out.append(item)
    return out


def is_auto(q):
    return ((q["type"] in AUTO_TYPES and q.get("key") is not None) or bool(q.get("code") and q.get("tests"))
            or qtypes.is_structured(q))


def public_question(q):
    """Ό,τι στέλνεται στον μαθητή: χωρίς απαντήσεις/κλειδιά."""
    p = {k: v for k, v in q.items() if k not in ("answer", "key", "tests", "options")}
    if q["type"] == "mc":
        p["options"] = q["options"]
    elif q["type"] == "num" and qtypes.is_structured(q):
        p["unit"] = qtypes.num_spec(q)[2]
    elif q["type"] == "match" and qtypes.is_structured(q):
        pairs, right = qtypes.match_spec(q)
        p["left"], p["right"] = [a for a, _ in pairs], right
    elif q["type"] == "fill" and qtypes.is_structured(q):
        n = iter(range(1000))
        p["text"] = qtypes.BLANK_RE.sub(lambda m: f"⟦{next(n)}⟧", q["text"])
        p["n_blanks"] = len(qtypes.blanks(q["text"]))
    return p


def _partial(pts, good, total):
    return round(pts * good / total * 2) / 2 if total else 0.0


def total_points(questions):
    return sum(q["points"] for q in questions)


# ------------------------------------------------------------------ διόρθωση
def norm_output(lines):
    out = []
    for l in lines:
        toks = []
        for t in l.replace(",", " ").split():
            try:
                f = float(t)
                toks.append(str(int(f)) if f == int(f) else f"{f:.6g}")
            except ValueError:
                toks.append(glossa.norm(t))
        if toks:
            out.append(" ".join(toks))
    return out


def run_outputs(code, inp):
    r = glossa.run(code, inp, trace=False)
    lines = [o["text"] for o in r["output"] if o["t"] == "out"]
    return r, lines


def compute_expected(q):
    """Υπολογίζει την αναμενόμενη έξοδο κάθε ελέγχου τρέχοντας τη λύση του καθηγητή."""
    ref = reference_code(q)
    errors = []
    for t in q.get("tests", []):
        r, lines = run_outputs(ref, t["input"])
        t["expected"] = lines
        if not r["ok"]:
            errors.append(f"Είσοδος «{t['input'][:30]}»: {r['error']} (γρ. {r.get('line')})")
    return errors


def grade_answer(q, ans):
    """Επιστρέφει dict με auto βαθμό (ή None αν θέλει διόρθωση από καθηγητή) και λεπτομέρειες."""
    pts = q["points"]
    if q["type"] == "tf" and q.get("key"):
        ok = ans == q["key"]
        return {"auto": pts if ok else 0.0, "max": pts, "correct": ok}
    if q["type"] == "mc" and q.get("key") is not None:
        ok = str(ans) == str(q["key"])
        return {"auto": pts if ok else 0.0, "max": pts, "correct": ok}
    if q["type"] == "num" and qtypes.is_structured(q):
        ok = qtypes.num_ok(q, ans)
        return {"auto": pts if ok else 0.0, "max": pts, "correct": ok, "key": qtypes.num_answer_text(q)}
    if q["type"] == "fill" and qtypes.is_structured(q):
        acc = qtypes.blanks(q["text"])
        given = ans if isinstance(ans, list) else []
        items = [qtypes.blank_ok(a, given[i] if i < len(given) else "") for i, a in enumerate(acc)]
        return {"auto": _partial(pts, sum(items), len(items)), "max": pts, "items": items,
                "key": [a[0] for a in acc]}
    if q["type"] == "match" and qtypes.is_structured(q):
        key = qtypes.match_key(q)
        given = ans if isinstance(ans, list) else []
        items = [i < len(given) and str(given[i]) == str(k) for i, k in enumerate(key)]
        return {"auto": _partial(pts, sum(items), len(items)), "max": pts, "items": items, "key": key}
    if q.get("code") and q.get("tests"):
        code = (ans or "").strip()
        if not code:
            return {"auto": 0.0, "max": pts, "tests": [], "note": "Κενή απάντηση"}
        details, passed = [], 0
        for t in q["tests"]:
            r, lines = run_outputs(code, t["input"])
            ok = r["ok"] and norm_output(lines) == norm_output(t.get("expected", []))
            passed += ok
            details.append({"input": t["input"], "ok": ok, "got": lines[:20],
                            "expected": t.get("expected", [])[:20],
                            "error": None if r["ok"] else f"{r['error']} (γρ. {r.get('line')})"})
        score = round(pts * passed / len(q["tests"]) * 2) / 2
        return {"auto": score, "max": pts, "tests": details, "passed": passed}
    return {"auto": None, "max": pts}


def grade_attempt(quiz, attempt):
    qs = json.loads(quiz["questions"])
    answers = json.loads(attempt["answers"] or "{}")
    old = json.loads(attempt["results"] or "{}")
    results, pending = {}, False
    for q in qs:
        r = grade_answer(q, answers.get(q["label"]))
        prev = old.get(q["label"], {})
        if "manual" in prev:
            r["manual"] = prev["manual"]
            r["comment"] = prev.get("comment", "")
        if r["auto"] is None and "manual" not in r:
            pending = True
        results[q["label"]] = r
    score = sum((r.get("manual") if r.get("manual") is not None else (r["auto"] or 0)) for r in results.values())
    return results, round(score, 2), pending


def finalize(quiz, attempt_id):
    """Διόρθωση, αποθήκευση και (αν δεν εκκρεμεί τίποτα) καταχώριση στο βαθμολόγιο."""
    att = db().execute("SELECT * FROM quiz_attempts WHERE id=?", (attempt_id,)).fetchone()
    results, score, pending = grade_attempt(quiz, att)
    status = "submitted" if pending else "graded"
    db().execute("UPDATE quiz_attempts SET results=?, score=?, status=? WHERE id=?",
                 (json.dumps(results, ensure_ascii=False), score, status, attempt_id))
    if status == "graded" and quiz["assessment_id"]:
        c = db().execute("""SELECT c.*, s.name AS subject_name FROM classes c JOIN subjects s ON s.id=c.subject_id
                            WHERE c.id=?""", (quiz["class_id"],)).fetchone()
        a = db().execute("SELECT * FROM assessments WHERE id=?", (quiz["assessment_id"],)).fetchone()
        st = db().execute("SELECT * FROM users WHERE id=?", (att["student_id"],)).fetchone()
        if a:
            save_grade(c, a, st, min(score, a["max_value"]))
    return status, score


def auto_close_expired(quiz):
    """Υποβάλλει αυτόματα όσες προσπάθειες έληξε ο χρόνος τους."""
    for att in db().execute("SELECT * FROM quiz_attempts WHERE quiz_id=? AND status='in_progress'", (quiz["id"],)):
        dl = parse_dt(att["deadline"])
        if dl and now() > dl + GRACE:
            db().execute("UPDATE quiz_attempts SET submitted=? WHERE id=?", (att["deadline"], att["id"]))
            finalize(quiz, att["id"])
    db().commit()


# ================================================================== καθηγητής
@bp.route("/tmima/<int:cid>/tests")
def index(cid):
    c = own_class(cid)
    quizzes = db().execute("""SELECT q.*,
            (SELECT COUNT(*) FROM quiz_attempts a WHERE a.quiz_id=q.id AND a.status<>'in_progress') AS n_done,
            (SELECT COUNT(*) FROM quiz_attempts a WHERE a.quiz_id=q.id AND a.status='submitted') AS n_pending
            FROM quizzes q WHERE q.class_id=? AND q.owner_id IS NULL ORDER BY q.id DESC""", (cid,)).fetchall()
    import practice
    import school
    weak, activity = practice.class_overview(cid)
    return render_template("quiz/index.html", c=c, tab="tests", tabs=school.TABS, quizzes=quizzes, weak=weak,
                           activity=activity,
                           students=class_students(cid), fmt_dt=fmt_dt, total=lambda q: total_points(json.loads(q["questions"])))


@bp.route("/tmima/<int:cid>/tests/new", methods=["GET", "POST"])
def new(cid):
    c = own_class(cid)
    is_pli = c["slug"] == "pliroforiki"
    if request.method == "POST":
        source = request.form.get("source")
        if source == "doc":
            d = q1("SELECT * FROM documents WHERE id=? AND subject_id=?", request.form.get("document_id", type=int),
                   c["subject_id"])
            if not d["data"]:
                flash("Αυτό το διαγώνισμα φτιάχτηκε με παλιότερη έκδοση. Φτιάξε νέο ή διάλεξε από την τράπεζα.", "error")
                return redirect(url_for("quiz.new", cid=cid))
            questions = build_questions(json.loads(d["data"]), is_pli)
            title = request.form.get("title") or d["title"]
        else:
            ids = [int(i) for i in request.form.getlist("qids")]
            if not ids:
                flash("Επίλεξε ερωτήσεις από την τράπεζα.", "error")
                return redirect(url_for("quiz.new", cid=cid))
            ph = ",".join("?" * len(ids))
            rows = db().execute(f"""SELECT q.*, s.code AS sec_code FROM questions q LEFT JOIN sections s
                                    ON s.id=q.section_id WHERE q.subject_id=? AND q.id IN ({ph}) ORDER BY q.qtype, q.id""",
                                [c["subject_id"], *ids]).fetchall()
            qs = [{"type": r["qtype"], "text": r["text"], "options": [o for o in (r["options"] or "").split("\n") if o],
                   "answer": r["answer"] or "", "points": r["points"] or 0, "section": r["sec_code"] or ""}
                  for r in rows]
            exam = {"themes": [{"name": "ΘΕΜΑ Α", "questions": qs}]}
            if sum(q["points"] for q in qs) != 100:
                gen._distribute_points(exam["themes"])
            questions = build_questions(exam, is_pli)
            title = request.form.get("title") or "Τεστ"
        if not questions:
            flash("Δεν βρέθηκαν ερωτήσεις.", "error")
            return redirect(url_for("quiz.new", cid=cid))
        dur = request.form.get("duration_min", type=int)
        qid = db().execute("""INSERT INTO quizzes(class_id, title, instructions, questions, duration_min, opens, closes,
                              shuffle, show_results) VALUES (?,?,?,?,?,?,?,?,?)""",
                           (cid, title, request.form.get("instructions", ""), json.dumps(questions, ensure_ascii=False),
                            dur or None, request.form.get("opens") or None, request.form.get("closes") or None,
                            1 if request.form.get("shuffle") else 0, request.form.get("show_results", "submit"))).lastrowid
        db().commit()
        flash("Το τεστ δημιουργήθηκε. Έλεγξε τις απαντήσεις-κλειδιά και δημοσίευσέ το.", "ok")
        return redirect(url_for("quiz.edit", cid=cid, qzid=qid))
    docs = db().execute("""SELECT id, title, created, data IS NOT NULL AS has_data FROM documents
                           WHERE subject_id=? AND kind='exam' ORDER BY id DESC LIMIT 40""", (c["subject_id"],)).fetchall()
    bank = db().execute("""SELECT q.*, s.code AS sec_code, s.title AS sec_title FROM questions q
                           LEFT JOIN sections s ON s.id=q.section_id WHERE q.subject_id=? ORDER BY s.ord, q.id
                           LIMIT 400""", (c["subject_id"],)).fetchall()
    return render_template("quiz/new.html", c=c, docs=docs, bank=bank, QTYPES=gen.QTYPES)


def _quiz(cid, qzid):
    c = own_class(cid)
    qz = q1("SELECT * FROM quizzes WHERE id=? AND class_id=?", qzid, cid)
    return c, qz


@bp.route("/tmima/<int:cid>/tests/<int:qzid>", methods=["GET", "POST"])
def edit(cid, qzid):
    c, qz = _quiz(cid, qzid)
    questions = json.loads(qz["questions"])
    if request.method == "POST":
        act = request.form.get("act", "save")
        if act == "delete":
            db().execute("DELETE FROM quizzes WHERE id=?", (qzid,))
            db().commit()
            flash("Το τεστ διαγράφηκε.", "ok")
            return redirect(url_for("quiz.index", cid=cid))
        errors = []
        for q in questions:
            L = q["label"]
            try:
                q["points"] = float(str(request.form.get(f"pts_{L}") or q["points"]).replace(",", "."))
            except ValueError:
                pass
            if q["type"] == "tf":
                q["key"] = request.form.get(f"key_{L}") or q.get("key")
            elif q["type"] == "mc" and request.form.get(f"key_{L}", "") != "":
                q["key"] = int(request.form.get(f"key_{L}"))
            elif q["type"] == "num" and request.form.get(f"num_{L}") is not None:
                q["options"] = [request.form.get(f"num_{L}", "").strip(), request.form.get(f"tol_{L}", "").strip()
                                or "1%", request.form.get(f"unit_{L}", "").strip()]
                if qtypes.parse_number(q["options"][0]) is None:
                    errors.append(f"{L}: η τιμή «{q['options'][0]}» δεν είναι αριθμός")
            if q.get("code"):
                raw = request.form.get(f"tests_{L}", "")
                blocks = [b.strip("\n") for b in re.split(r"^\s*-{3,}\s*$", raw, flags=re.M)]
                q["tests"] = [{"input": b} for b in blocks if b.strip()]
                errors += [f"{L}: πρόβλημα στη λύση του καθηγητή: {e}" for e in compute_expected(q)]
        fields = dict(title=request.form.get("title") or qz["title"],
                      instructions=request.form.get("instructions", ""),
                      duration_min=request.form.get("duration_min", type=int) or None,
                      opens=request.form.get("opens") or None, closes=request.form.get("closes") or None,
                      shuffle=1 if request.form.get("shuffle") else 0,
                      show_results=request.form.get("show_results", "submit"))
        published = qz["published"]
        if act == "publish":
            published = 1
        elif act == "unpublish":
            published = 0
        db().execute("""UPDATE quizzes SET title=:title, instructions=:instructions, duration_min=:duration_min,
                        opens=:opens, closes=:closes, shuffle=:shuffle, show_results=:show_results, questions=:q,
                        published=:p WHERE id=:id""",
                     {**fields, "q": json.dumps(questions, ensure_ascii=False), "p": published, "id": qzid})
        total = total_points(questions)
        if published and not qz["assessment_id"]:
            aid = db().execute("""INSERT INTO assessments(class_id, title, kind, max_value, date)
                                  VALUES (?,?,?,?,?)""", (cid, fields["title"], "τεστ", total or 100,
                                                         (fields["opens"] or now().isoformat())[:10])).lastrowid
            db().execute("UPDATE quizzes SET assessment_id=? WHERE id=?", (aid, qzid))
        elif qz["assessment_id"]:
            db().execute("UPDATE assessments SET title=?, max_value=? WHERE id=?", (fields["title"], total or 100,
                                                                              qz["assessment_id"]))
        if act == "publish" and not qz["published"]:
            for s in class_students(cid):
                notify(s["id"], f"Νέο online τεστ: {fields['title']}",
                       f"{c['subject_name']}" + (f" · έως {fmt_dt(fields['closes'])}" if fields["closes"] else ""),
                       url_for("quiz.student_take", qzid=qzid), email=False)
        db().commit()
        for e in errors:
            flash(f"Προσοχή – {e}", "error")
        if act == "publish" and not qz["published"]:
            import cal
            w = cal.overload_warning(cid, fields["closes"] or fields["opens"] or now().isoformat())
            if w:
                flash(w, "error")
        flash({"publish": "Το τεστ δημοσιεύτηκε και οι μαθητές ειδοποιήθηκαν.",
               "unpublish": "Το τεστ αποσύρθηκε."}.get(act, "Αποθηκεύτηκε."), "ok")
        return redirect(url_for("quiz.edit", cid=cid, qzid=qzid))
    return render_template("quiz/edit.html", c=c, qz=qz, questions=questions, QTYPES=gen.QTYPES,
                           GREEK=gen.GREEK_LETTERS, total=total_points(questions), is_auto=is_auto, qt=qtypes,
                           has_ai=ai.available(get_settings()))


@bp.post("/tmima/<int:cid>/tests/<int:qzid>/suggest-inputs/<label>")
def suggest_inputs(cid, qzid, label):
    """Το AI προτείνει τιμές εισόδου για τον αυτόματο έλεγχο ενός προγράμματος."""
    c, qz = _quiz(cid, qzid)
    q = next((x for x in json.loads(qz["questions"]) if x["label"] == label), None)
    if not q or not reference_code(q):
        abort(404)
    prompt = ("Για το παρακάτω πρόγραμμα σε ΓΛΩΣΣΑ δώσε 4 διαφορετικά σενάρια τιμών εισόδου για τις εντολές ΔΙΑΒΑΣΕ, "
              "ώστε να ελέγχονται η κανονική περίπτωση και οι οριακές περιπτώσεις (π.χ. έλεγχοι εγκυρότητας, τιμή "
              "τερματισμού). Οι τιμές κάθε σεναρίου γράφονται με τη σειρά που διαβάζονται, χωρισμένες με κενά "
              "ή αλλαγές γραμμής· κείμενα σε 'εισαγωγικά'. Κράτα κάθε σενάριο μικρό (έως 40 τιμές). "
              'Επέστρεψε ΜΟΝΟ JSON: {"inputs": ["...", "..."]}\n\n'
              f"Εκφώνηση: {q['text']}\n\nΠρόγραμμα:\n```\n{reference_code(q)}```")
    try:
        data, _ = ai.ask(get_settings(), prompt, want_json=True, parse=ai.parse_json)
        inputs = [str(x) for x in data.get("inputs", [])][:6]
        good = [i for i in inputs if run_outputs(reference_code(q), i)[0]["ok"]]
        return jsonify({"ok": True, "inputs": good or inputs})
    except ai.AIError as e:
        return jsonify({"ok": False, "error": str(e)})


@bp.route("/tmima/<int:cid>/tests/<int:qzid>/results")
def results(cid, qzid):
    c, qz = _quiz(cid, qzid)
    auto_close_expired(qz)
    atts = {a["student_id"]: a for a in db().execute("SELECT * FROM quiz_attempts WHERE quiz_id=?", (qzid,))}
    questions = json.loads(qz["questions"])
    # ανάλυση ανά ερώτηση: ποσοστό επιτυχίας
    stats = []
    done = [a for a in atts.values() if a["status"] != "in_progress"]
    for q in questions:
        got = []
        for a in done:
            r = json.loads(a["results"] or "{}").get(q["label"])
            if r:
                v = r.get("manual") if r.get("manual") is not None else r.get("auto")
                if v is not None and q["points"]:
                    got.append(v / q["points"])
        stats.append({"label": q["label"], "value": round(sum(got) / len(got) * 100, 1) if got else 0, "n": len(got)})
    return render_template("quiz/results.html", c=c, qz=qz, students=class_students(cid), atts=atts,
                           total=total_points(questions), fmt=fmt_grade, fmt_dt=fmt_dt, stats=stats)


@bp.route("/tmima/<int:cid>/tests/<int:qzid>/review/<int:aid>", methods=["GET", "POST"])
def review(cid, qzid, aid):
    c, qz = _quiz(cid, qzid)
    att = q1("SELECT * FROM quiz_attempts WHERE id=? AND quiz_id=?", aid, qzid)
    questions = json.loads(qz["questions"])
    if request.method == "POST":
        res = json.loads(att["results"] or "{}")
        for q in questions:
            L = q["label"]
            raw = (request.form.get(f"m_{L}") or "").strip().replace(",", ".")
            r = res.setdefault(L, {"max": q["points"], "auto": None})
            if raw == "":
                r.pop("manual", None)
            else:
                try:
                    r["manual"] = max(0.0, min(float(raw), q["points"]))
                except ValueError:
                    flash(f"Μη έγκυρος βαθμός στο {L}.", "error")
            r["comment"] = request.form.get(f"c_{L}", "").strip()
        db().execute("UPDATE quiz_attempts SET results=? WHERE id=?", (json.dumps(res, ensure_ascii=False), aid))
        status, score = finalize(qz, aid)
        if status == "graded":
            notify(att["student_id"], f"Βαθμολογήθηκε το τεστ «{qz['title']}»", f"Βαθμός: {fmt_grade(score)}",
                   url_for("quiz.student_take", qzid=qzid), email=False)
        db().commit()
        flash("Η διόρθωση αποθηκεύτηκε." + (" Ο βαθμός πέρασε στο βαθμολόγιο." if status == "graded" else
                                            " Εκκρεμούν ερωτήσεις χωρίς βαθμό."), "ok")
        return redirect(url_for("quiz.review", cid=cid, qzid=qzid, aid=aid))
    student = q1("SELECT * FROM users WHERE id=?", att["student_id"])
    return render_template("quiz/review.html", c=c, qz=qz, att=att, student=student, questions=questions,
                           answers=json.loads(att["answers"] or "{}"), res=json.loads(att["results"] or "{}"),
                           GREEK=gen.GREEK_LETTERS, fmt=fmt_grade, fmt_dt=fmt_dt, has_ai=ai.available(get_settings()))


@bp.post("/tmima/<int:cid>/tests/<int:qzid>/review/<int:aid>/suggest/<label>")
def suggest_score(cid, qzid, aid, label):
    """Πρόταση βαθμού από AI για ερώτηση ανάπτυξης (ο καθηγητής αποφασίζει)."""
    c, qz = _quiz(cid, qzid)
    att = q1("SELECT * FROM quiz_attempts WHERE id=? AND quiz_id=?", aid, qzid)
    q = next((x for x in json.loads(qz["questions"]) if x["label"] == label), None)
    ans = json.loads(att["answers"] or "{}").get(label, "")
    if not q:
        abort(404)
    prompt = (f"Βαθμολόγησε την απάντηση μαθητή σε ερώτηση {c['subject_name']} με άριστα {q['points']} μονάδες, "
              "όπως θα έκανε βαθμολογητής Πανελλαδικών. Επέστρεψε ΜΟΝΟ JSON "
              '{"score": αριθμός, "comment": "1-2 προτάσεις: τι είναι σωστό και τι λείπει"}.\n\n'
              f"Ερώτηση: {q['text']}\n\nΕνδεικτική απάντηση: {q['answer']}\n\nΑπάντηση μαθητή: {ans or '(κενή)'}")
    try:
        data, _ = ai.ask(get_settings(), prompt, want_json=True, parse=ai.parse_json)
        score = max(0.0, min(float(data.get("score", 0)), q["points"]))
        return jsonify({"ok": True, "score": score, "comment": str(data.get("comment", ""))})
    except (ai.AIError, ValueError, TypeError) as e:
        return jsonify({"ok": False, "error": str(e)})


# ================================================================== μαθητής
def _student_quiz(qzid):
    qz = q1("""SELECT q.*, c.name AS class_name, s.name AS subject_name, s.slug FROM quizzes q
               JOIN classes c ON c.id=q.class_id JOIN subjects s ON s.id=c.subject_id WHERE q.id=?""", qzid)
    if not qz["published"] or not db().execute("SELECT 1 FROM enrollments WHERE class_id=? AND student_id=?",
                                                 (qz["class_id"], g.user["id"])).fetchone():
        abort(403)
    if qz["owner_id"] and qz["owner_id"] != g.user["id"]:      # εξάσκηση άλλου μαθητή
        abort(403)
    return qz


def quiz_state(qz):
    t = now()
    if qz["opens"] and t < parse_dt(qz["opens"]):
        return "not_open"
    if qz["closes"] and t > parse_dt(qz["closes"]):
        return "closed"
    return "open"


def my_attempt(qzid):
    return db().execute("SELECT * FROM quiz_attempts WHERE quiz_id=? AND student_id=?", (qzid, g.user["id"])).fetchone()


def _expired(att):
    dl = parse_dt(att["deadline"])
    return dl is not None and now() > dl + GRACE


@bp.route("/my/test/<int:qzid>")
def student_take(qzid):
    qz = _student_quiz(qzid)
    att = my_attempt(qzid)
    if att and att["status"] == "in_progress" and _expired(att):
        db().execute("UPDATE quiz_attempts SET submitted=? WHERE id=?", (att["deadline"], att["id"]))
        finalize(qz, att["id"])
        db().commit()
        att = my_attempt(qzid)
    questions = json.loads(qz["questions"])
    if att and att["status"] == "in_progress":
        order = json.loads(att["q_order"] or "null") or [q["label"] for q in questions]
        by = {q["label"]: q for q in questions}
        public = [public_question(by[L]) for L in order if L in by]
        return render_template("quiz/student_take.html", qz=qz, att=att, questions=public,
                               answers=json.loads(att["answers"] or "{}"), GREEK=gen.GREEK_LETTERS,
                               deadline=att["deadline"], total=total_points(questions))
    show = None
    if att and att["status"] != "in_progress":
        sr = qz["show_results"]
        state = quiz_state(qz)
        show = sr == "submit" or (sr == "close" and state == "closed")
    return render_template("quiz/student_result.html" if att else "quiz/student_intro.html", qz=qz, att=att,
                           state=quiz_state(qz), questions=questions, show=show, total=total_points(questions),
                           answers=json.loads(att["answers"] or "{}") if att else {},
                           res=json.loads(att["results"] or "{}") if att else {},
                           GREEK=gen.GREEK_LETTERS, fmt=fmt_grade, fmt_dt=fmt_dt)


@bp.post("/my/test/<int:qzid>/start")
def student_start(qzid):
    qz = _student_quiz(qzid)
    if my_attempt(qzid):
        return redirect(url_for("quiz.student_take", qzid=qzid))
    if quiz_state(qz) != "open":
        flash("Το τεστ δεν είναι ανοιχτό αυτή τη στιγμή.", "error")
        return redirect(url_for("quiz.student_take", qzid=qzid))
    start = now()
    deadline = None
    if qz["duration_min"]:
        deadline = start + timedelta(minutes=qz["duration_min"])
    if qz["closes"]:
        close = parse_dt(qz["closes"])
        deadline = min(deadline, close) if deadline else close
    labels = [q["label"] for q in json.loads(qz["questions"])]
    if qz["shuffle"]:
        random.shuffle(labels)
    db().execute("""INSERT INTO quiz_attempts(quiz_id, student_id, started, deadline, q_order)
                    VALUES (?,?,?,?,?)""", (qzid, g.user["id"], start.isoformat(),
                                            deadline.isoformat() if deadline else None, json.dumps(labels)))
    db().commit()
    return redirect(url_for("quiz.student_take", qzid=qzid))


def _collect_answers(form, questions):
    ans = {}
    for q in questions:
        if q["type"] in LIST_TYPES and qtypes.is_structured(q):
            n = len(qtypes.blanks(q["text"])) if q["type"] == "fill" else len(qtypes.match_spec(q)[0])
            vals = [(form.get(f"a_{q['label']}_{i}") or "")[:200] for i in range(n)]
            if any(vals):
                ans[q["label"]] = vals
            continue
        v = form.get(f"a_{q['label']}")
        if v is not None and v != "":
            ans[q["label"]] = v[:20000]
    return ans


@bp.post("/my/test/<int:qzid>/save")
def student_save(qzid):
    """Αυτόματη αποθήκευση απαντήσεων κάθε λίγα δευτερόλεπτα."""
    qz = _student_quiz(qzid)
    att = my_attempt(qzid)
    if not att or att["status"] != "in_progress" or _expired(att):
        return jsonify({"ok": False, "expired": True})
    ans = _collect_answers(request.form, json.loads(qz["questions"]))
    db().execute("UPDATE quiz_attempts SET answers=? WHERE id=?", (json.dumps(ans, ensure_ascii=False), att["id"]))
    db().commit()
    return jsonify({"ok": True, "saved": now().strftime("%H:%M:%S")})


@bp.post("/my/test/<int:qzid>/submit")
def student_submit(qzid):
    qz = _student_quiz(qzid)
    att = my_attempt(qzid)
    if not att or att["status"] != "in_progress":
        return redirect(url_for("quiz.student_take", qzid=qzid))
    if not _expired(att):          # μετά τη λήξη κρατάμε την τελευταία αυτόματη αποθήκευση
        ans = _collect_answers(request.form, json.loads(qz["questions"]))
        db().execute("UPDATE quiz_attempts SET answers=? WHERE id=?", (json.dumps(ans, ensure_ascii=False), att["id"]))
    db().execute("UPDATE quiz_attempts SET submitted=? WHERE id=?", (now().isoformat(), att["id"]))
    status, score = finalize(qz, att["id"])
    c = db().execute("SELECT teacher_id FROM classes WHERE id=?", (qz["class_id"],)).fetchone()
    if c and c["teacher_id"] and status == "submitted":
        notify(c["teacher_id"], f"Τεστ προς διόρθωση: {g.user['full_name']}", qz["title"],
               url_for("quiz.review", cid=qz["class_id"], qzid=qzid, aid=att["id"]), email=False)
    db().commit()
    flash("Το τεστ υποβλήθηκε!", "ok")
    return redirect(url_for("quiz.student_take", qzid=qzid))


def student_quizzes(class_ids, student_id):
    """Για τις σελίδες μαθητή: τα δημοσιευμένα τεστ με την κατάστασή τους."""
    if not class_ids:
        return []
    ph = ",".join("?" * len(class_ids))
    rows = db().execute(f"""SELECT q.*, s.name AS subject_name, a.status AS att_status, a.score
            FROM quizzes q JOIN classes c ON c.id=q.class_id JOIN subjects s ON s.id=c.subject_id
            LEFT JOIN quiz_attempts a ON a.quiz_id=q.id AND a.student_id=?
            WHERE q.published=1 AND q.owner_id IS NULL AND q.class_id IN ({ph}) ORDER BY q.id DESC""",
                        [student_id, *class_ids]).fetchall()
    return [(r, quiz_state(r)) for r in rows]


TOKEN_RE = re.compile(r"⟦(\d+)⟧")


def fill_inputs(html, label, values):
    """Στη θέση κάθε κενού ένα πεδίο συμπλήρωσης (σελίδα τεστ μαθητή)."""
    from markupsafe import Markup, escape
    vals = values if isinstance(values, list) else []
    def rep(m):
        i = int(m.group(1))
        v = vals[i] if i < len(vals) else ""
        return (f'<input class="blank" name="a_{escape(label)}_{i}" value="{escape(v)}" autocomplete="off" '
                f'aria-label="Κενό {i + 1}" size="{max(6, len(v) + 1)}">')
    return Markup(TOKEN_RE.sub(rep, str(html)))


def fill_show(q, ans, res):
    """Το κείμενο με τις απαντήσεις του μαθητή (✓/✗) και τη σωστή όπου έκανε λάθος."""
    import render
    from markupsafe import Markup, escape
    given = ans if isinstance(ans, list) else []
    items = (res or {}).get("items") or []
    acc = qtypes.blanks(q["text"])
    n = iter(range(1000))
    html = render.to_html(qtypes.BLANK_RE.sub(lambda m: f"⟦{next(n)}⟧", q["text"]))
    def rep(m):
        i = int(m.group(1))
        g = given[i] if i < len(given) and given[i] else "—"
        ok = items[i] if i < len(items) else False
        fix = "" if ok or i >= len(acc) else f' <span class="fix">{escape(acc[i][0])}</span>'
        return f'<mark class="{"ok" if ok else "bad"}">{escape(g)}</mark>{fix}'
    return Markup(TOKEN_RE.sub(rep, html))


def init_app(app):
    app.register_blueprint(bp)
    app.jinja_env.filters["fill_inputs"] = fill_inputs
    app.jinja_env.globals["fill_show"] = fill_show
    app.jinja_env.globals["qt"] = qtypes
    app.jinja_env.globals["quiz_fmt_dt"] = fmt_dt

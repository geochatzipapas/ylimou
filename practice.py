"""Εξάσκηση από τα λάθη: εντοπισμός αδύναμων σημείων και προσωπικά τεστ εξάσκησης με AI (ή από την τράπεζα).

Τα τεστ εξάσκησης είναι «ιδιωτικά» τεστ (quizzes.owner_id = μαθητής): διορθώνονται αυτόματα με τον ίδιο μηχανισμό
αλλά δεν περνούν στο βαθμολόγιο και δεν εμφανίζονται σε άλλους.
"""
import json
import random
from datetime import date

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

import ai
import generator as gen
import qtypes
from db import get_db, get_settings
from school import student_classes

bp = Blueprint("practice", __name__)
AUTO = ("tf", "mc", "fill", "match", "num")
DAILY_LIMIT = 5
N_QUESTIONS = 8


def db():
    return get_db()


def _value(r):
    if r is None:
        return None
    return r.get("manual") if r.get("manual") is not None else r.get("auto")


def mistakes(student_id, class_id, limit=40):
    """Ερωτήσεις που ο μαθητής έχασε μονάδες (τεστ και εξασκήσεις), οι πιο πρόσφατες πρώτα."""
    out = []
    rows = db().execute("""SELECT a.*, q.questions, q.owner_id, q.title FROM quiz_attempts a
                           JOIN quizzes q ON q.id=a.quiz_id WHERE a.student_id=? AND q.class_id=?
                           AND a.status IN ('submitted','graded') ORDER BY a.submitted DESC""",
                        (student_id, class_id)).fetchall()
    for a in rows:
        res = json.loads(a["results"] or "{}")
        ans = json.loads(a["answers"] or "{}")
        for q in json.loads(a["questions"]):
            v = _value(res.get(q["label"]))
            if v is None or not q["points"]:
                continue
            ratio = v / q["points"]
            out.append({"text": q["text"], "answer": q["answer"], "type": q["type"], "section": q.get("section", ""),
                        "ratio": ratio, "given": ans.get(q["label"]), "practice": bool(a["owner_id"]),
                        "quiz": a["title"], "q": q})
    return out


def section_titles(class_id):
    c = db().execute("SELECT subject_id FROM classes WHERE id=?", (class_id,)).fetchone()
    return {r["code"]: r["title"] for r in db().execute(
        "SELECT code, title FROM sections WHERE subject_id=? AND code IS NOT NULL", (c["subject_id"],))}


def section_stats(items, titles):
    """Ποσοστό επιτυχίας ανά ενότητα (μόνο ενότητες με ≥2 ερωτήσεις)."""
    agg = {}
    for it in items:
        key = it["section"] or "—"
        a = agg.setdefault(key, [0.0, 0])
        a[0] += it["ratio"]
        a[1] += 1
    out = []
    for k, (s, n) in agg.items():
        title = titles.get(k, "Χωρίς ενότητα" if k == "—" else k)
        label = (f"{k} " if k != "—" else "") + title
        out.append({"code": k, "title": title, "value": round(s / n * 100), "n": n,
                    "label": label if len(label) <= 40 else label[:38] + "…"})
    return sorted(out, key=lambda x: x["value"])


def weak_points(student_id, class_id):
    items = mistakes(student_id, class_id)
    titles = section_titles(class_id)
    stats = section_stats(items, titles)
    wrong = [i for i in items if i["ratio"] < 0.75]
    return items, wrong, stats


# ------------------------------------------------------------------ δημιουργία εξάσκησης
def _bank_practice(c, weak_codes, n):
    rows = db().execute(f"""SELECT q.*, s.code AS sec_code FROM questions q LEFT JOIN sections s ON s.id=q.section_id
                            WHERE q.subject_id=? AND q.qtype IN ({','.join('?' * len(AUTO))})""",
                        [c["subject_id"], *AUTO]).fetchall()
    qs = []
    for r in rows:
        q = {"type": r["qtype"], "text": r["text"], "options": [o for o in (r["options"] or "").split("\n") if o],
             "answer": r["answer"] or "", "points": 1, "section": r["sec_code"] or ""}
        if r["qtype"] in ("tf", "mc") or qtypes.is_structured(q):
            qs.append(q)
    weak = [q for q in qs if q["section"] in weak_codes]
    random.shuffle(weak)
    rest = [q for q in qs if q not in weak]
    random.shuffle(rest)
    return (weak + rest)[:n]


def _ai_practice(c, wrong, weak_codes):
    subj = db().execute("SELECT * FROM subjects WHERE id=?", (c["subject_id"],)).fetchone()
    sections = []
    for code in weak_codes:          # η ενότητα και οι υποενότητές της (π.χ. 2.1 → 2.1.3)
        sections += db().execute("""SELECT * FROM sections WHERE subject_id=? AND (code=? OR code LIKE ?)
                                    ORDER BY ord LIMIT 6""", (c["subject_id"], code, f"{code}.%")).fetchall()
    examples = "\n".join(f"- ({w['section'] or '—'}) {w['text'][:300]}\n  Σωστή απάντηση: {str(w['answer'])[:300]}"
                         for w in wrong[:8])
    prompt = f"""Μάθημα: {subj['name']}
Ένας μαθητής Λυκείου έκανε λάθη στις παρακάτω ερωτήσεις. Φτιάξε {N_QUESTIONS} ΝΕΕΣ ερωτήσεις εξάσκησης πάνω στις
ίδιες έννοιες (όχι ίδιες ερωτήσεις), από εύκολες προς πιο απαιτητικές, ώστε να καταλάβει τι δεν είχε καταλάβει.
Χρησιμοποίησε ΜΟΝΟ τύπους που διορθώνονται αυτόματα: "tf", "mc", "fill", "match", "num".
Στο "answer" κάθε ερώτησης γράψε σύντομη ΕΞΗΓΗΣΗ γιατί αυτή είναι η σωστή απάντηση (2-3 προτάσεις), γιατί ο μαθητής
θα τη διαβάσει μετά την υποβολή.
{gen.MATH_HINT}
{gen.QTYPE_SPEC}

Επέστρεψε ΜΟΝΟ JSON: {{"themes": [{{"name": "Εξάσκηση", "questions": [{{"type": "...", "text": "...", "options": [],
"pairs": [], "value": null, "answer": "εξήγηση", "points": 1, "section": "κωδικός ενότητας"}}]}}]}}

ΛΑΘΗ ΤΟΥ ΜΑΘΗΤΗ:
{examples or '(δεν υπάρχουν ακόμη λάθη· φτιάξε γενική επανάληψη στις ενότητες)'}

ΥΛΗ ΑΔΥΝΑΜΩΝ ΕΝΟΤΗΤΩΝ:
{gen.build_material(sections, 12000) if sections else '(χωρίς υλικό)'}"""

    def parse(text):
        exam = gen._exam_from_json(ai.parse_json(text), {"difficulty": "μέτρια"})
        qs = [q for th in exam["themes"] for q in th["questions"]
              if q["type"] in ("tf", "mc") or (q["type"] in AUTO and qtypes.is_structured(q))]
        if len(qs) < 3:
            raise ValueError("λίγες ερωτήσεις που διορθώνονται αυτόματα")
        return qs

    qs, _ = ai.ask(get_settings(), prompt, want_json=True, parse=parse)
    return qs


def _my_class(cid):
    c = db().execute("""SELECT c.*, s.name AS subject_name, s.slug FROM classes c JOIN subjects s ON s.id=c.subject_id
                        JOIN enrollments e ON e.class_id=c.id WHERE c.id=? AND e.student_id=?""",
                     (cid, g.user["id"])).fetchone()
    if not c:
        abort(403)
    return c


@bp.route("/my/practice")
def student_practice():
    me = g.user["id"]
    classes = student_classes(me)
    cid = request.args.get("cid", type=int) or (classes[0]["id"] if classes else None)
    c = next((x for x in classes if x["id"] == cid), None)
    data = {}
    if c:
        items, wrong, stats = weak_points(me, c["id"])
        history = db().execute("""SELECT q.id, q.title, q.created, a.score, a.status,
                                  (SELECT COUNT(*) FROM json_each(q.questions)) AS n FROM quizzes q
                                  LEFT JOIN quiz_attempts a ON a.quiz_id=q.id AND a.student_id=?
                                  WHERE q.owner_id=? AND q.class_id=? ORDER BY q.id DESC LIMIT 20""",
                               (me, me, c["id"])).fetchall()
        trend = [{"label": f"{h['created'][8:10]}/{h['created'][5:7]}", "value": round(h["score"] / h["n"] * 100)}
                 for h in reversed(history) if h["score"] is not None and h["n"]]
        today = db().execute("""SELECT COUNT(*) FROM quizzes WHERE owner_id=? AND date(created)=date('now','localtime')""",
                             (me,)).fetchone()[0]
        data = {"stats": stats[:8], "wrong": wrong[:6], "n_items": len(items), "history": history, "trend": trend,
                "left": max(0, DAILY_LIMIT - today)}
    return render_template("practice/student.html", classes=classes, c=c, has_ai=ai.available(get_settings()),
                           N=N_QUESTIONS, **data)


@bp.post("/my/practice/<int:cid>/new")
def student_practice_new(cid):
    import quiz
    c = _my_class(cid)
    me = g.user["id"]
    today = db().execute("SELECT COUNT(*) FROM quizzes WHERE owner_id=? AND date(created)=date('now','localtime')",
                         (me,)).fetchone()[0]
    pending = db().execute("""SELECT q.id FROM quizzes q LEFT JOIN quiz_attempts a ON a.quiz_id=q.id AND a.student_id=?
                              WHERE q.owner_id=? AND q.class_id=? AND (a.id IS NULL OR a.status='in_progress')
                              ORDER BY q.id DESC LIMIT 1""", (me, me, cid)).fetchone()
    if pending:              # υπάρχει εξάσκηση που δεν τελείωσε: συνέχισε εκείνη
        flash("Ολοκλήρωσε πρώτα αυτή την εξάσκηση.", "ok")
        return redirect(url_for("quiz.student_take", qzid=pending["id"]))
    if today >= DAILY_LIMIT:
        flash(f"Έφτασες το όριο των {DAILY_LIMIT} εξασκήσεων για σήμερα. Τα λέμε αύριο! 💪", "error")
        return redirect(url_for("practice.student_practice", cid=cid))
    _, wrong, stats = weak_points(me, cid)
    weak_codes = [s["code"] for s in stats if s["value"] < 75 and s["code"] != "—"][:4]
    qs, source = [], "AI"
    if ai.available(get_settings()):
        try:
            qs = _ai_practice(c, wrong, weak_codes)
        except Exception as e:  # noqa: BLE001
            print(f"[practice] AI: {e}")
    if not qs:
        qs, source = _bank_practice(c, weak_codes, N_QUESTIONS), "τράπεζα"
    if not qs:
        flash("Δεν υπάρχουν ακόμη ερωτήσεις για εξάσκηση σε αυτό το μάθημα.", "error")
        return redirect(url_for("practice.student_practice", cid=cid))
    for q in qs:
        q["points"] = 1
    questions = quiz.build_questions({"themes": [{"name": "Εξάσκηση", "questions": qs}]}, False)
    for i, q in enumerate(questions, 1):
        q["label"] = f"Ε{i}"
    title = f"Εξάσκηση {date.today():%d/%m}" + (f" · {', '.join(weak_codes[:2])}" if weak_codes else "")
    qid = db().execute("""INSERT INTO quizzes(class_id, title, instructions, questions, show_results, published,
                          owner_id, sections) VALUES (?,?,?,?,?,?,?,?)""",
                       (cid, title, f"Προσωπική εξάσκηση ({source}). Δεν μετράει στον βαθμό σου.",
                        json.dumps(questions, ensure_ascii=False), "submit", 1, me, json.dumps(weak_codes))).lastrowid
    db().commit()
    return redirect(url_for("quiz.student_take", qzid=qid))


# ------------------------------------------------------------------ καθηγητής
def class_overview(cid):
    """Αδύναμες ενότητες τμήματος (από τα κανονικά τεστ) και δραστηριότητα εξάσκησης ανά μαθητή."""
    from school import class_students
    titles = section_titles(cid)
    items = []
    students = class_students(cid)
    for s in students:
        items += [i for i in mistakes(s["id"], cid, 200) if not i["practice"]]
    stats = section_stats(items, titles)
    activity = {r["owner_id"]: (r["n"], r["avg"]) for r in db().execute(
        """SELECT q.owner_id, COUNT(*) n, AVG(a.score * 100.0 / (SELECT COUNT(*) FROM json_each(q.questions))) avg
           FROM quizzes q JOIN quiz_attempts a ON a.quiz_id=q.id AND a.student_id=q.owner_id
           WHERE q.class_id=? AND q.owner_id IS NOT NULL AND a.status<>'in_progress' GROUP BY q.owner_id""", (cid,))}
    return stats[:10], [(s, activity.get(s["id"])) for s in students]


def init_app(app):
    app.register_blueprint(bp)

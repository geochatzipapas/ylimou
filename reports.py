"""Έλεγχος προόδου ανά περίοδο (τρίμηνο): βαθμοί, παρουσίες, αξιολόγηση καθηγητή, σχόλιο, δημοσίευση σε γονείς."""
import json
from datetime import date

from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

import ai
from db import get_db, get_settings
from school import (CRITERIA, PERIODS, STATUSES, fmt_grade, my_children, notify, parents_of, student_classes, to20)

bp = Blueprint("rep", __name__)


def db():
    return get_db()


def school_year(today=None):
    t = today or date.today()
    return t.year if t.month >= 9 else t.year - 1


def period_dates(label, year=None):
    y = year or school_year()
    feb_end = 29 if (y + 1) % 4 == 0 else 28
    return {"Α΄ Τρίμηνο": (f"{y}-09-01", f"{y}-11-30"), "Β΄ Τρίμηνο": (f"{y}-12-01", f"{y + 1}-02-{feb_end}"),
            "Γ΄ Τρίμηνο": (f"{y + 1}-03-01", f"{y + 1}-06-30"),
            "Ετήσια": (f"{y}-09-01", f"{y + 1}-06-30")}.get(label, (f"{y}-09-01", f"{y + 1}-06-30"))


def current_period():
    t = date.today()
    for p in PERIODS[:3]:
        a, b = period_dates(p)
        if a <= t.isoformat() <= b:
            return p
    return PERIODS[0]


def build(student_id, start, end, period):
    """Τα στοιχεία της αναφοράς για κάθε τμήμα του μαθητή."""
    out = []
    for c in student_classes(student_id):
        grades = db().execute("""SELECT a.title, a.kind, a.date, a.max_value, g.value, g.comment FROM assessments a
                                 JOIN grades g ON g.assessment_id=a.id AND g.student_id=?
                                 WHERE a.class_id=? AND a.date BETWEEN ? AND ? ORDER BY a.date, a.id""",
                              (student_id, c["id"], start, end)).fetchall()
        g20 = [to20(r["value"], r["max_value"]) for r in grades if r["max_value"]]
        avg = sum(g20) / len(g20) if g20 else None
        att = db().execute("""SELECT l.hours, COALESCE(a.status, 'παρών') AS status FROM lessons l
                              LEFT JOIN attendance a ON a.lesson_id=l.id AND a.student_id=?
                              WHERE l.class_id=? AND l.date BETWEEN ? AND ?""", (student_id, c["id"], start, end)).fetchall()
        counts = {s: 0 for s in STATUSES}
        for r in att:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        rate = (counts["παρών"] + counts["καθυστέρηση"]) / len(att) * 100 if att else None
        ev = db().execute("SELECT * FROM evaluations WHERE class_id=? AND student_id=? AND period=?",
                          (c["id"], student_id, period)).fetchone()
        # τάση: μέσος όρος πριν από την περίοδο
        prev = db().execute("""SELECT a.max_value, g.value FROM assessments a JOIN grades g ON g.assessment_id=a.id
                               AND g.student_id=? WHERE a.class_id=? AND a.date < ?""",
                            (student_id, c["id"], start)).fetchall()
        p20 = [to20(r["value"], r["max_value"]) for r in prev if r["max_value"]]
        prev_avg = sum(p20) / len(p20) if p20 else None
        practice = db().execute("""SELECT COUNT(*) FROM quizzes WHERE owner_id=? AND class_id=?
                                   AND date(created) BETWEEN ? AND ?""", (student_id, c["id"], start, end)).fetchone()[0]
        out.append({"c": c, "grades": grades, "avg": avg, "prev_avg": prev_avg, "lessons": len(att), "counts": counts,
                    "rate": rate, "ev": ev, "practice": practice,
                    "trend": [{"label": f"{(r['date'] or '')[8:10]}/{(r['date'] or '')[5:7]}", "value": round(to20(r["value"], r["max_value"]), 1)}
                              for r in grades if r["max_value"]]})
    return out


def overall(blocks):
    avgs = [b["avg"] for b in blocks if b["avg"] is not None]
    rates = [b["rate"] for b in blocks if b["rate"] is not None]
    return {"avg": sum(avgs) / len(avgs) if avgs else None, "rate": sum(rates) / len(rates) if rates else None,
            "absences": sum(b["counts"]["απών"] for b in blocks)}


def _report(rid):
    r = db().execute("""SELECT r.*, u.full_name AS student_name FROM reports r JOIN users u ON u.id=r.student_id
                        WHERE r.id=?""", (rid,)).fetchone()
    if not r:
        abort(404)
    return r


def _period_from_label(label):
    return next((p for p in PERIODS if label.startswith(p)), label)


def render_report(r, editable=False):
    blocks = build(r["student_id"], r["start"], r["end"], _period_from_label(r["label"]))
    return render_template("rep/report.html", r=r, blocks=blocks, tot=overall(blocks), fmt=fmt_grade,
                           CRITERIA=CRITERIA, s=get_settings(), editable=editable,
                           comments=json.loads(r["comments"] or "{}"), has_ai=ai.available(get_settings()),
                           parents=parents_of(r["student_id"]))


# ================================================================== διαχειριστής
@bp.route("/ektheseis", methods=["GET", "POST"])
def index():
    period = request.values.get("period") or current_period()
    year = request.values.get("year", type=int) or school_year()
    start, end = period_dates(period, year)
    label = f"{period} {year}-{str(year + 1)[2:]}"
    if request.method == "POST":
        act = request.form.get("act")
        start, end = request.form.get("start") or start, request.form.get("end") or end
        ids = [int(x) for x in request.form.getlist("sid")]
        if act == "create":
            n = 0
            for sid in ids:
                n += db().execute("""INSERT INTO reports(student_id, label, start, end, created_by) VALUES (?,?,?,?,?)
                                     ON CONFLICT(student_id, label) DO UPDATE SET start=excluded.start, end=excluded.end""",
                                  (sid, label, start, end, g.user["id"])).rowcount
            db().commit()
            flash(f"Έτοιμες {n} αναφορές «{label}». Έλεγξέ τες και δημοσίευσέ τες στους γονείς.", "ok")
        elif act == "publish":
            n = 0
            for r in db().execute(f"""SELECT r.*, u.full_name FROM reports r JOIN users u ON u.id=r.student_id
                                      WHERE r.label=? AND r.student_id IN ({','.join('?' * len(ids)) or 'NULL'})""",
                                  [label, *ids]).fetchall():
                n += publish(r)
            db().commit()
            flash(f"Δημοσιεύτηκαν {n} αναφορές και ειδοποιήθηκαν οι γονείς.", "ok")
        return redirect(url_for("rep.index", period=period, year=year))
    students = db().execute("""SELECT u.*, (SELECT GROUP_CONCAT(c.name, ', ') FROM enrollments e JOIN classes c
                               ON c.id=e.class_id WHERE e.student_id=u.id) AS classes FROM users u
                               WHERE u.role='student' AND u.active=1 ORDER BY u.full_name""").fetchall()
    reps = {r["student_id"]: r for r in db().execute("SELECT * FROM reports WHERE label=?", (label,))}
    evals = {r["student_id"]: r["n"] for r in db().execute(
        "SELECT student_id, COUNT(*) n FROM evaluations WHERE period=? GROUP BY student_id", (period,))}
    return render_template("rep/index.html", students=students, reps=reps, evals=evals, period=period, year=year,
                           label=label, start=start, end=end, PERIODS=PERIODS)


def publish(r):
    if r["published"]:
        return 0
    db().execute("UPDATE reports SET published=? WHERE id=?", (date.today().isoformat(), r["id"]))
    name = r["full_name"] if "full_name" in r.keys() else r["student_name"]
    for p in parents_of(r["student_id"]):
        notify(p["id"], f"📄 Έλεγχος προόδου: {name}", f"{r['label']} – δείτε και εκτυπώστε την αναφορά.",
               url_for("rep.parent_report", rid=r["id"]), email=True)
    notify(r["student_id"], f"📄 Έλεγχος προόδου {r['label']}", "", url_for("rep.student_report", rid=r["id"]),
           email=False)
    import privacy
    privacy.log("δημοσίευση ελέγχου προόδου", "student", r["student_id"], f"{name} · {r['label']}")
    return 1


@bp.route("/ektheseis/<int:rid>", methods=["GET", "POST"])
def report(rid):
    r = _report(rid)
    if request.method == "POST":
        comments = {k[2:]: v.strip() for k, v in request.form.items() if k.startswith("c_")}
        db().execute("UPDATE reports SET general=?, comments=? WHERE id=?",
                     (request.form.get("general", "").strip(), json.dumps(comments, ensure_ascii=False), rid))
        if request.form.get("act") == "publish":
            publish(_report(rid))
            flash("Δημοσιεύτηκε και οι γονείς ειδοποιήθηκαν.", "ok")
        else:
            flash("Αποθηκεύτηκε.", "ok")
        db().commit()
        return redirect(url_for("rep.report", rid=rid))
    return render_report(r, editable=True)


@bp.post("/ektheseis/<int:rid>/suggest")
def suggest(rid):
    """Πρόταση γενικού σχολίου από AI (χωρίς όνομα μαθητή)."""
    r = _report(rid)
    blocks = build(r["student_id"], r["start"], r["end"], _period_from_label(r["label"]))
    lines = []
    for b in blocks:
        ev = b["ev"]
        crit = ", ".join(f"{lab} {ev[k]}/5" for k, lab in CRITERIA if ev and ev[k]) if ev else ""
        lines.append(f"- {b['c']['subject_name']}: μέσος όρος {fmt_grade(b['avg']) if b['avg'] is not None else '—'}/20"
                     f" (πριν: {fmt_grade(b['prev_avg']) if b['prev_avg'] is not None else '—'}), παρουσίες "
                     f"{round(b['rate']) if b['rate'] is not None else '—'}%, εξασκήσεις {b['practice']}. {crit}. "
                     f"{(ev['comment'] if ev and ev['comment'] else '')}")
    prompt = ("Γράψε ένα σύντομο γενικό σχόλιο (3-4 προτάσεις) για τον έλεγχο προόδου μαθητή φροντιστηρίου, για τους "
              "γονείς. Ειλικρινές και ενθαρρυντικό: τι πάει καλά, πού χρειάζεται προσπάθεια, μία συγκεκριμένη πρόταση. "
              "Χωρίς όνομα, χωρίς χαιρετισμούς, χωρίς υπογραφή.\n\nΣτοιχεία ανά μάθημα:\n" + "\n".join(lines))
    try:
        text, _ = ai.ask(get_settings(), prompt)
        return jsonify({"ok": True, "text": text.strip()})
    except ai.AIError as e:
        return jsonify({"ok": False, "error": str(e)})


# ================================================================== γονέας / μαθητής
@bp.route("/parent/report/<int:rid>")
def parent_report(rid):
    r = _report(rid)
    if r["student_id"] not in {k["id"] for k in my_children()} or not r["published"]:
        abort(403)
    return render_report(r)


@bp.route("/my/report/<int:rid>")
def student_report(rid):
    r = _report(rid)
    if r["student_id"] != g.user["id"] or not r["published"]:
        abort(403)
    return render_report(r)


def published_for(student_id):
    return db().execute("SELECT * FROM reports WHERE student_id=? AND published IS NOT NULL ORDER BY start DESC",
                        (student_id,)).fetchall()


def init_app(app):
    app.register_blueprint(bp)
    app.jinja_env.globals["reports_for"] = published_for

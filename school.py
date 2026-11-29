"""Σχολική οργάνωση: τμήματα, μαθητές/γονείς, παρουσίες, βαθμολόγιο, εργασίες, υλικό, αξιολόγηση,
πύλες μαθητή και γονέα, ειδοποιήσεις."""
import os
import re
import smtplib
import threading
import uuid
from datetime import date
from email.message import EmailMessage

from flask import (Blueprint, abort, flash, g, jsonify, redirect, render_template, request, send_file,
                   session, url_for)
from werkzeug.security import generate_password_hash

import ai
import auth
import render
from db import DATA_DIR, get_db, get_settings

bp = Blueprint("school", __name__)
SUBMIT_DIR = os.path.join(DATA_DIR, "uploads", "submissions")
os.makedirs(SUBMIT_DIR, exist_ok=True)

STATUSES = ["παρών", "απών", "δικαιολογημένη", "καθυστέρηση"]
STATUS_SHORT = {"παρών": "Π", "απών": "Α", "δικαιολογημένη": "Δ", "καθυστέρηση": "Κ"}
KINDS = ["διαγώνισμα", "τεστ", "εργασία", "προφορικό"]
PERIODS = ["Α΄ Τρίμηνο", "Β΄ Τρίμηνο", "Γ΄ Τρίμηνο", "Ετήσια"]
CRITERIA = [("participation", "Συμμετοχή"), ("consistency", "Συνέπεια"),
            ("understanding", "Κατανόηση"), ("progress", "Πρόοδος")]
TABS = [("students", "👥 Μαθητές"), ("attendance", "🗓 Παρουσίες"), ("grades", "📊 Βαθμολόγιο"),
        ("assignments", "📝 Εργασίες"), ("tests", "🧪 Τεστ"), ("schedule", "🕒 Πρόγραμμα"),
        ("announcements", "📣 Ανακοινώσεις"), ("material", "📚 Υλικό"), ("evaluation", "⭐ Αξιολόγηση"),
        ("stats", "📈 Στατιστικά")]


# ================================================================== βοηθητικά
def db():
    return get_db()


def q1(sql, *args):
    row = db().execute(sql, args).fetchone()
    if row is None:
        abort(404)
    return row


def own_class(cid):
    """Το τμήμα πρέπει να ανήκει στον καθηγητή (ο διαχειριστής βλέπει όλα)."""
    c = q1("""SELECT c.*, s.name AS subject_name, s.slug, s.grade, u.full_name AS teacher_name
              FROM classes c JOIN subjects s ON s.id=c.subject_id LEFT JOIN users u ON u.id=c.teacher_id
              WHERE c.id=?""", cid)
    if c["teacher_id"] != g.user["id"] and not g.user["is_admin"]:
        abort(403)
    return c


def class_students(cid):
    return db().execute("""SELECT u.* FROM enrollments e JOIN users u ON u.id=e.student_id
                           WHERE e.class_id=? ORDER BY u.full_name""", (cid,)).fetchall()


def parents_of(student_id):
    return db().execute("""SELECT u.*, pl.relation FROM parent_links pl JOIN users u ON u.id=pl.parent_id
                           WHERE pl.student_id=? ORDER BY u.full_name""", (student_id,)).fetchall()


def teacher_can_see_student(student_id):
    if g.user["is_admin"]:
        return True
    return db().execute("""SELECT 1 FROM enrollments e JOIN classes c ON c.id=e.class_id
                           WHERE e.student_id=? AND c.teacher_id=?""", (student_id, g.user["id"])).fetchone()


def fmt_grade(v):
    if v is None:
        return "—"
    return f"{v:.1f}".rstrip("0").rstrip(".").replace(".", ",")


def to20(value, max_value):
    return value * 20.0 / max_value if max_value else None


# ------------------------------------------------------------------ ειδοποιήσεις
def _send_email(settings, to, subject, body, raise_errors=False):
    try:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = settings.get("smtp_from") or settings.get("smtp_user")
        msg["To"] = to
        msg.set_content(body)
        with smtplib.SMTP(settings["smtp_host"], int(settings.get("smtp_port") or 587), timeout=20) as s:
            s.starttls()
            if settings.get("smtp_user"):
                s.login(settings["smtp_user"], settings.get("smtp_password", ""))
            s.send_message(msg)
    except Exception as e:  # noqa: BLE001
        if raise_errors:
            raise
        print(f"[email] αποτυχία αποστολής σε {to}: {e}")


def notify(user_id, title, body="", link="", email=True):
    db().execute("INSERT INTO notifications(user_id, title, body, link) VALUES (?,?,?,?)",
                 (user_id, title, body, link))
    import webpush
    webpush.send(user_id, title, body, link)          # ειδοποίηση στο κινητό (αν την έχει ενεργοποιήσει)
    if email:
        s = get_settings()
        u = db().execute("SELECT email FROM users WHERE id=?", (user_id,)).fetchone()
        if s.get("smtp_host") and u and u["email"]:
            school = s.get("school_name") or "ΎληΜου"
            threading.Thread(target=_send_email, daemon=True,
                             args=(s, u["email"], f"{school}: {title}", f"{body}\n\n— {school}")).start()


# ------------------------------------------------------------------ υπολογισμοί
def student_report(cid, sid):
    """Βαθμοί και παρουσίες ενός μαθητή σε ένα τμήμα."""
    grades = db().execute("""SELECT a.*, g.value, g.comment FROM assessments a
                             LEFT JOIN grades g ON g.assessment_id=a.id AND g.student_id=?
                             WHERE a.class_id=? ORDER BY COALESCE(a.date, ''), a.id""", (sid, cid)).fetchall()
    graded = [(r, to20(r["value"], r["max_value"])) for r in grades if r["value"] is not None]
    avg = sum(v for _, v in graded) / len(graded) if graded else None
    att = db().execute("""SELECT l.*, a.status, a.note FROM lessons l
                          LEFT JOIN attendance a ON a.lesson_id=l.id AND a.student_id=?
                          WHERE l.class_id=? ORDER BY l.date, l.id""", (sid, cid)).fetchall()
    counts = {s: 0 for s in STATUSES}
    absence_hours = 0.0
    for r in att:
        st = r["status"] or "παρών"
        counts[st] += 1
        if st in ("απών", "δικαιολογημένη"):
            absence_hours += r["hours"] or 1
    lessons = len(att)
    rate = (counts["παρών"] + counts["καθυστέρηση"]) / lessons * 100 if lessons else None
    evals = db().execute("SELECT * FROM evaluations WHERE class_id=? AND student_id=? ORDER BY id",
                         (cid, sid)).fetchall()
    return {"grades": grades, "graded": graded, "avg": avg, "attendance": att, "counts": counts,
            "absence_hours": absence_hours, "lessons": lessons, "rate": rate, "evaluations": evals}


# ================================================================== καθηγητής: τμήμα
@bp.route("/tmima/<int:cid>")
def class_page(cid):
    c = own_class(cid)
    tab = request.args.get("tab", "students")
    if tab not in dict(TABS):
        tab = "students"
    students = class_students(cid)
    ctx = {"c": c, "tab": tab, "tabs": TABS, "students": students, "today": date.today().isoformat()}
    if tab == "students":
        ctx["parents"] = {s["id"]: parents_of(s["id"]) for s in students}
        ctx["creds"] = session.pop("creds", None)
        code = ensure_join_code(cid)
        url = join_url(code)
        ctx.update(join_code=pretty_code(code), join_link=url, join_qr=_qr.svg(url, size=180),
                   join_local=is_local_url(url), lan_url=lan_suggestion(), join_open=c["join_open"],
                   is_admin=g.user["is_admin"], signup=get_settings().get("allow_signup") == "1")
    elif tab == "attendance":
        lessons = db().execute("SELECT * FROM lessons WHERE class_id=? ORDER BY date DESC, id DESC", (cid,)).fetchall()
        marks = {}
        for r in db().execute("""SELECT a.* FROM attendance a JOIN lessons l ON l.id=a.lesson_id
                                 WHERE l.class_id=?""", (cid,)):
            marks[(r["lesson_id"], r["student_id"])] = r["status"]
        ctx.update(lessons=lessons, marks=marks, STATUS_SHORT=STATUS_SHORT,
                   reports={s["id"]: student_report(cid, s["id"]) for s in students})
    elif tab == "grades":
        assessments = db().execute("SELECT * FROM assessments WHERE class_id=? ORDER BY COALESCE(date,''), id",
                                   (cid,)).fetchall()
        values = {(r["assessment_id"], r["student_id"]): r["value"]
                  for r in db().execute("SELECT * FROM grades WHERE class_id=?", (cid,))}
        ctx.update(assessments=assessments, values=values, KINDS=KINDS, fmt=fmt_grade,
                   reports={s["id"]: student_report(cid, s["id"]) for s in students},
                   docs=db().execute("""SELECT id, title FROM documents WHERE subject_id=? AND kind='exam'
                                        ORDER BY id DESC LIMIT 30""", (c["subject_id"],)).fetchall())
    elif tab == "assignments":
        ctx["assignments"] = db().execute("""SELECT a.*, d.title AS doc_title,
                (SELECT COUNT(*) FROM submissions s WHERE s.assignment_id=a.id) AS n_sub,
                (SELECT COUNT(*) FROM submissions s WHERE s.assignment_id=a.id AND s.grade IS NOT NULL) AS n_graded
                FROM assignments a LEFT JOIN documents d ON d.id=a.document_id
                WHERE a.class_id=? ORDER BY COALESCE(a.due, '9999') DESC, a.id DESC""", (cid,)).fetchall()
        ctx["docs"] = db().execute("SELECT id, kind, title FROM documents WHERE subject_id=? ORDER BY id DESC LIMIT 60",
                                   (c["subject_id"],)).fetchall()
    elif tab == "material":
        ctx["docs"] = db().execute("""SELECT d.*, cd.published FROM documents d
                LEFT JOIN class_documents cd ON cd.document_id=d.id AND cd.class_id=?
                WHERE d.subject_id=? ORDER BY d.id DESC""", (cid, c["subject_id"])).fetchall()
    elif tab == "evaluation":
        period = request.args.get("period", PERIODS[0])
        ctx.update(period=period, PERIODS=PERIODS, CRITERIA=CRITERIA,
                   evals={r["student_id"]: r for r in db().execute(
                       "SELECT * FROM evaluations WHERE class_id=? AND period=?", (cid, period))},
                   reports={s["id"]: student_report(cid, s["id"]) for s in students}, fmt=fmt_grade,
                   has_ai=ai.available(get_settings()))
    elif tab == "stats":
        reports = {s["id"]: student_report(cid, s["id"]) for s in students}
        assessments = db().execute("SELECT * FROM assessments WHERE class_id=? ORDER BY COALESCE(date,''), id",
                                   (cid,)).fetchall()
        trend = []
        for a in assessments:
            vals = [to20(r["value"], a["max_value"]) for r in
                    db().execute("SELECT value FROM grades WHERE assessment_id=?", (a["id"],))]
            if vals:
                trend.append({"label": a["title"], "value": round(sum(vals) / len(vals), 2), "n": len(vals)})
        lessons = db().execute("SELECT * FROM lessons WHERE class_id=? ORDER BY date, id", (cid,)).fetchall()
        att_trend = []
        for l in lessons:
            rows = db().execute("SELECT status FROM attendance WHERE lesson_id=?", (l["id"],)).fetchall()
            n = len(students) or 1
            present = n - sum(1 for r in rows if r["status"] in ("απών", "δικαιολογημένη"))
            att_trend.append({"label": f"{l['date'][8:10]}/{l['date'][5:7]}", "value": round(present / n * 100, 1)})
        ctx.update(reports=reports, fmt=fmt_grade, charts={
            "avg": [{"label": s["full_name"], "value": round(reports[s["id"]]["avg"], 2)}
                    for s in students if reports[s["id"]]["avg"] is not None],
            "absences": [{"label": s["full_name"], "value": reports[s["id"]]["absence_hours"]} for s in students],
            "trend": trend, "attendance": att_trend})
    return render_template("school/class.html", **ctx)


# ------------------------------------------------------------------ μαθητές & γονείς
@bp.post("/tmima/<int:cid>/students/add")
def pupil_add(cid):
    own_class(cid)
    creds = []
    try:
        name = request.form.get("full_name", "").strip()
        if not name:
            raise ValueError("Δώσε ονοματεπώνυμο μαθητή.")
        sid, user, pw = auth.create_user("student", name, request.form.get("username"),
                                         email=request.form.get("email", ""))
        db().execute("INSERT OR IGNORE INTO enrollments(class_id, student_id) VALUES (?,?)", (cid, sid))
        creds.append({"role": "Μαθητής", "name": name, "username": user, "password": pw})
        pname = request.form.get("parent_name", "").strip()
        if pname:
            pid, puser, ppw = auth.create_user("parent", pname, email=request.form.get("parent_email", ""),
                                               phone=request.form.get("parent_phone", ""))
            db().execute("INSERT INTO parent_links(parent_id, student_id) VALUES (?,?)", (pid, sid))
            creds.append({"role": f"Γονέας του/της {name}", "name": pname, "username": puser, "password": ppw})
        db().commit()
        session["creds"] = creds
    except ValueError as e:
        db().rollback()
        flash(str(e), "error")
    return redirect(url_for("school.class_page", cid=cid, tab="students"))


@bp.post("/tmima/<int:cid>/students/enroll")
def pupil_enroll(cid):
    """Εγγραφή υπάρχοντος μαθητή (π.χ. από άλλο τμήμα) με το όνομα χρήστη του."""
    own_class(cid)
    u = db().execute("SELECT * FROM users WHERE username=? AND role='student'",
                     (request.form.get("username", "").strip(),)).fetchone()
    if not u:
        flash("Δεν βρέθηκε μαθητής με αυτό το όνομα χρήστη.", "error")
    else:
        db().execute("INSERT OR IGNORE INTO enrollments(class_id, student_id) VALUES (?,?)", (cid, u["id"]))
        db().commit()
        flash(f"Ο/Η {u['full_name']} προστέθηκε στο τμήμα.", "ok")
    return redirect(url_for("school.class_page", cid=cid, tab="students"))


@bp.post("/tmima/<int:cid>/students/<int:sid>/remove")
def pupil_remove(cid, sid):
    own_class(cid)
    db().execute("DELETE FROM enrollments WHERE class_id=? AND student_id=?", (cid, sid))
    db().commit()
    flash("Ο μαθητής αφαιρέθηκε από το τμήμα (ο λογαριασμός και το ιστορικό του παραμένουν).", "ok")
    return redirect(url_for("school.class_page", cid=cid, tab="students"))


@bp.post("/tmima/<int:cid>/students/<int:sid>/parent")
def guardian_add(cid, sid):
    own_class(cid)
    st = q1("SELECT * FROM users WHERE id=? AND role='student'", sid)
    existing = request.form.get("username", "").strip()
    try:
        if existing:
            p = db().execute("SELECT * FROM users WHERE username=? AND role='parent'", (existing,)).fetchone()
            if not p:
                raise ValueError("Δεν βρέθηκε γονέας με αυτό το όνομα χρήστη.")
            db().execute("INSERT OR IGNORE INTO parent_links(parent_id, student_id) VALUES (?,?)", (p["id"], sid))
            flash(f"Ο λογαριασμός {p['full_name']} συνδέθηκε με τον/την {st['full_name']}.", "ok")
        else:
            name = request.form.get("full_name", "").strip()
            if not name:
                raise ValueError("Δώσε ονοματεπώνυμο γονέα.")
            pid, user, pw = auth.create_user("parent", name, email=request.form.get("email", ""),
                                             phone=request.form.get("phone", ""))
            db().execute("INSERT INTO parent_links(parent_id, student_id) VALUES (?,?)", (pid, sid))
            session["creds"] = [{"role": f"Γονέας του/της {st['full_name']}", "name": name,
                                 "username": user, "password": pw}]
        db().commit()
    except ValueError as e:
        db().rollback()
        flash(str(e), "error")
    return redirect(url_for("school.class_page", cid=cid, tab="students"))


@bp.post("/tmima/<int:cid>/users/<int:uid>/reset")
def reset_password(cid, uid):
    own_class(cid)
    u = q1("SELECT * FROM users WHERE id=? AND role IN ('student','parent')", uid)
    ok = db().execute("""SELECT 1 FROM enrollments e WHERE e.class_id=? AND (e.student_id=? OR e.student_id IN
                         (SELECT student_id FROM parent_links WHERE parent_id=?))""", (cid, uid, uid)).fetchone()
    if not ok:
        abort(403)
    pw = auth.new_password()
    db().execute("UPDATE users SET password_hash=?, must_change=1 WHERE id=?", (generate_password_hash(pw), uid))
    import privacy
    privacy.log("επαναφορά κωδικού", "user", uid, u["full_name"])
    db().commit()
    session["creds"] = [{"role": auth.ROLE_LABELS[u["role"]], "name": u["full_name"], "username": u["username"],
                         "password": pw}]
    return redirect(url_for("school.class_page", cid=cid, tab="students"))


# ------------------------------------------------------------------ παρουσίες
@bp.post("/tmima/<int:cid>/lessons/add")
def lesson_add(cid):
    own_class(cid)
    d = request.form.get("date") or date.today().isoformat()
    lid = db().execute("INSERT INTO lessons(class_id, date, hours, topic) VALUES (?,?,?,?)",
                       (cid, d, float(request.form.get("hours") or 1), request.form.get("topic", "").strip())).lastrowid
    db().commit()
    return redirect(url_for("school.lesson", cid=cid, lid=lid))


@bp.route("/tmima/<int:cid>/lessons/<int:lid>", methods=["GET", "POST"])
def lesson(cid, lid):
    c = own_class(cid)
    l = q1("SELECT * FROM lessons WHERE id=? AND class_id=?", lid, cid)
    students = class_students(cid)
    if request.method == "POST":
        if request.form.get("delete"):
            db().execute("DELETE FROM lessons WHERE id=?", (lid,))
            db().commit()
            flash("Το μάθημα διαγράφηκε.", "ok")
            return redirect(url_for("school.class_page", cid=cid, tab="attendance"))
        db().execute("UPDATE lessons SET date=?, hours=?, topic=? WHERE id=?",
                     (request.form.get("date") or l["date"], float(request.form.get("hours") or 1),
                      request.form.get("topic", "").strip(), lid))
        notify_on = get_settings().get("notify_absence") == "1"
        sent = 0
        for s in students:
            st = request.form.get(f"s_{s['id']}", "παρών")
            if st not in STATUSES:
                st = "παρών"
            note = request.form.get(f"n_{s['id']}", "").strip()
            prev = db().execute("SELECT * FROM attendance WHERE lesson_id=? AND student_id=?", (lid, s["id"])).fetchone()
            if (prev and prev["status"] != st) or (not prev and st != "παρών"):
                import privacy
                privacy.log("παρουσία", "student", s["id"], f"{s['full_name']} · {c['subject_name']} "
                            f"{request.form.get('date') or l['date']}: {prev['status'] if prev else '—'} → {st}")
            notified = prev["notified"] if prev and prev["status"] == st else 0
            db().execute("""INSERT INTO attendance(lesson_id, student_id, status, note, notified) VALUES (?,?,?,?,?)
                            ON CONFLICT(lesson_id, student_id) DO UPDATE SET status=excluded.status,
                            note=excluded.note, notified=excluded.notified""", (lid, s["id"], st, note, notified))
            # ενημέρωση γονέα για απουσία ή καθυστέρηση
            if notify_on and st in ("απών", "καθυστέρηση") and not notified:
                when = l["date"] if not request.form.get("date") else request.form.get("date")
                for p in parents_of(s["id"]):
                    notify(p["id"], f"{'Απουσία' if st == 'απών' else 'Καθυστέρηση'}: {s['full_name']}",
                           f"Ο/Η {s['full_name']} σημειώθηκε «{st}» στο μάθημα {c['subject_name']} "
                           f"({c['name']}) στις {when}." + (f" Σημείωση: {note}" if note else ""),
                           url_for("school.parent_child", sid=s["id"]))
                    sent += 1
                db().execute("UPDATE attendance SET notified=1 WHERE lesson_id=? AND student_id=?", (lid, s["id"]))
        db().commit()
        flash("Οι παρουσίες αποθηκεύτηκαν." + (f" Στάλθηκαν {sent} ειδοποιήσεις σε γονείς." if sent else ""), "ok")
        return redirect(url_for("school.class_page", cid=cid, tab="attendance"))
    marks = {r["student_id"]: r for r in db().execute("SELECT * FROM attendance WHERE lesson_id=?", (lid,))}
    suggest = {}
    if request.args.get("meeting", type=int):       # προτάσεις από το online μάθημα
        import meet
        suggest = meet.suggested_status(request.args.get("meeting", type=int), students)
    return render_template("school/lesson.html", c=c, l=l, students=students, marks=marks, STATUSES=STATUSES,
                           suggest=suggest)


# ------------------------------------------------------------------ βαθμολόγιο
@bp.post("/tmima/<int:cid>/assessments/add")
def assessment_add(cid):
    own_class(cid)
    title = request.form.get("title", "").strip()
    if not title:
        flash("Δώσε τίτλο (π.χ. «Διαγώνισμα Κεφ. 2»).", "error")
    else:
        db().execute("INSERT INTO assessments(class_id, title, kind, max_value, date, document_id) VALUES (?,?,?,?,?,?)",
                     (cid, title, request.form.get("kind", "διαγώνισμα"), float(request.form.get("max_value") or 20),
                      request.form.get("date") or date.today().isoformat(), request.form.get("document_id") or None))
        db().commit()
        if request.form.get("kind", "διαγώνισμα") in ("διαγώνισμα", "τεστ") and request.form.get("date", "") >= \
                date.today().isoformat():
            import cal
            w = cal.overload_warning(cid, request.form.get("date"))
            if w:
                flash(w, "error")
    return redirect(url_for("school.class_page", cid=cid, tab="grades"))


@bp.post("/tmima/<int:cid>/assessments/<int:aid>/delete")
def assessment_delete(cid, aid):
    own_class(cid)
    db().execute("DELETE FROM assessments WHERE id=? AND class_id=?", (aid, cid))
    db().commit()
    return redirect(url_for("school.class_page", cid=cid, tab="grades"))


def _parse_grade(raw, max_value):
    raw = (raw or "").strip().replace(",", ".")
    if raw == "":
        return None
    v = float(raw)
    if v < 0 or v > max_value:
        raise ValueError
    return v


def save_grade(c, a, student, value, comment=""):
    """Αποθήκευση βαθμού + ειδοποίηση γονέων για νέο/αλλαγμένο βαθμό."""
    prev = db().execute("SELECT value FROM grades WHERE assessment_id=? AND student_id=?",
                        (a["id"], student["id"])).fetchone()
    import privacy
    if value is None:
        if prev is not None:
            privacy.log("διαγραφή βαθμού", "student", student["id"],
                        f"{student['full_name']} · {c['subject_name']} – {a['title']}: {fmt_grade(prev['value'])} → —")
        db().execute("DELETE FROM grades WHERE assessment_id=? AND student_id=?", (a["id"], student["id"]))
        return False
    if prev is None or prev["value"] != value:
        privacy.log("βαθμός" if prev is None else "αλλαγή βαθμού", "student", student["id"],
                    f"{student['full_name']} · {c['subject_name']} – {a['title']}: "
                    f"{fmt_grade(prev['value']) if prev else '—'} → {fmt_grade(value)}")
    db().execute("""INSERT INTO grades(class_id, student_id, assessment_id, value, comment) VALUES (?,?,?,?,?)
                    ON CONFLICT(assessment_id, student_id) DO UPDATE SET value=excluded.value,
                    comment=excluded.comment, updated=CURRENT_TIMESTAMP""",
                 (c["id"], student["id"], a["id"], value, comment))
    if (prev is None or prev["value"] != value) and get_settings().get("notify_grade") == "1":
        for p in parents_of(student["id"]):
            notify(p["id"], f"Νέος βαθμός: {student['full_name']}",
                   f"{c['subject_name']} – {a['title']}: {fmt_grade(value)}/{fmt_grade(a['max_value'])}",
                   url_for("school.parent_child", sid=student["id"]))
        return True
    return False


@bp.post("/tmima/<int:cid>/grades")
def grades_save(cid):
    c = own_class(cid)
    students = class_students(cid)
    assessments = db().execute("SELECT * FROM assessments WHERE class_id=?", (cid,)).fetchall()
    errors, changed = 0, 0
    for a in assessments:
        for s in students:
            key = f"g_{a['id']}_{s['id']}"
            if key not in request.form:
                continue
            try:
                v = _parse_grade(request.form[key], a["max_value"])
            except ValueError:
                errors += 1
                continue
            changed += save_grade(c, a, s, v)
    db().commit()
    if errors:
        flash(f"{errors} βαθμοί δεν αποθηκεύτηκαν (εκτός ορίων ή μη αριθμοί).", "error")
    flash(f"Το βαθμολόγιο αποθηκεύτηκε. {changed} νέοι/αλλαγμένοι βαθμοί.", "ok")
    return redirect(url_for("school.class_page", cid=cid, tab="grades"))


# ------------------------------------------------------------------ εργασίες
@bp.post("/tmima/<int:cid>/assignments/add")
def assignment_add(cid):
    c = own_class(cid)
    title = request.form.get("title", "").strip()
    if not title:
        flash("Δώσε τίτλο εργασίας.", "error")
        return redirect(url_for("school.class_page", cid=cid, tab="assignments"))
    doc_id = request.form.get("document_id") or None
    max_g = float(request.form.get("max_grade") or 20)
    due = request.form.get("due") or None
    aid = db().execute("""INSERT INTO assignments(class_id, title, description, document_id, due, max_grade)
                          VALUES (?,?,?,?,?,?)""",
                       (cid, title, request.form.get("description", ""), doc_id, due, max_g)).lastrowid
    # στήλη στο βαθμολόγιο
    db().execute("""INSERT INTO assessments(class_id, title, kind, max_value, date, assignment_id)
                    VALUES (?,?,?,?,?,?)""", (cid, title, "εργασία", max_g, due or date.today().isoformat(), aid))
    if doc_id:
        db().execute("INSERT OR IGNORE INTO class_documents(class_id, document_id) VALUES (?,?)", (cid, doc_id))
    for s in class_students(cid):
        notify(s["id"], f"Νέα εργασία: {title}", f"{c['subject_name']}" + (f" · Παράδοση έως {due}" if due else ""),
               url_for("school.student_assignment", aid=aid), email=False)
    db().commit()
    flash("Η εργασία δημιουργήθηκε και οι μαθητές ειδοποιήθηκαν.", "ok")
    return redirect(url_for("school.assignment", cid=cid, aid=aid))


@bp.route("/tmima/<int:cid>/assignments/<int:aid>", methods=["GET", "POST"])
def assignment(cid, aid):
    c = own_class(cid)
    a = q1("SELECT * FROM assignments WHERE id=? AND class_id=?", aid, cid)
    students = class_students(cid)
    if request.method == "POST":
        if request.form.get("delete"):
            db().execute("DELETE FROM assignments WHERE id=?", (aid,))
            db().commit()
            flash("Η εργασία διαγράφηκε.", "ok")
            return redirect(url_for("school.class_page", cid=cid, tab="assignments"))
        asmt = db().execute("SELECT * FROM assessments WHERE assignment_id=?", (aid,)).fetchone()
        for s in students:
            raw = request.form.get(f"g_{s['id']}")
            fb = request.form.get(f"f_{s['id']}", "").strip()
            if raw is None:
                continue
            try:
                v = _parse_grade(raw, a["max_grade"])
            except ValueError:
                flash(f"Μη έγκυρος βαθμός για {s['full_name']}.", "error")
                continue
            sub = db().execute("SELECT * FROM submissions WHERE assignment_id=? AND student_id=?",
                               (aid, s["id"])).fetchone()
            if sub is None and (v is not None or fb):
                db().execute("INSERT INTO submissions(assignment_id, student_id, text, submitted) VALUES (?,?,?,NULL)",
                             (aid, s["id"], ""))
            if v is not None or fb or sub:
                db().execute("""UPDATE submissions SET grade=?, feedback=?, graded=CASE WHEN ? IS NULL THEN NULL
                                ELSE CURRENT_TIMESTAMP END WHERE assignment_id=? AND student_id=?""",
                             (v, fb, v, aid, s["id"]))
            if asmt:
                save_grade(c, asmt, s, v, fb)
            if v is not None and (sub is None or sub["grade"] != v):
                notify(s["id"], f"Βαθμολογήθηκε η εργασία «{a['title']}»", f"Βαθμός: {fmt_grade(v)}/{fmt_grade(a['max_grade'])}",
                       url_for("school.student_assignment", aid=aid), email=False)
        db().commit()
        flash("Οι βαθμοί και τα σχόλια αποθηκεύτηκαν.", "ok")
        return redirect(url_for("school.assignment", cid=cid, aid=aid))
    subs = {r["student_id"]: r for r in db().execute("SELECT * FROM submissions WHERE assignment_id=?", (aid,))}
    doc = db().execute("SELECT id, title FROM documents WHERE id=?", (a["document_id"],)).fetchone() if a["document_id"] else None
    return render_template("school/assignment.html", c=c, a=a, students=students, subs=subs, doc=doc, fmt=fmt_grade)


@bp.route("/submission/<int:subid>/file")
def submission_file(subid):
    s = q1("""SELECT s.*, a.class_id FROM submissions s JOIN assignments a ON a.id=s.assignment_id
              WHERE s.id=?""", subid)
    own_class(s["class_id"])
    return _send_submission(s)


def _send_submission(s):
    if not s["stored_name"]:
        abort(404)
    path = os.path.join(SUBMIT_DIR, s["stored_name"])
    if not os.path.exists(path):
        abort(404)
    return send_file(path, as_attachment=True, download_name=s["filename"])


# ------------------------------------------------------------------ υλικό
@bp.post("/tmima/<int:cid>/material")
def material_publish(cid):
    c = own_class(cid)
    did = int(request.form.get("document_id"))
    q1("SELECT id FROM documents WHERE id=? AND subject_id=?", did, c["subject_id"])
    if request.form.get("publish") == "1":
        db().execute("INSERT OR IGNORE INTO class_documents(class_id, document_id) VALUES (?,?)", (cid, did))
        d = db().execute("SELECT title FROM documents WHERE id=?", (did,)).fetchone()
        for s in class_students(cid):
            notify(s["id"], f"Νέο υλικό: {d['title']}", c["subject_name"],
                   url_for("school.student_document", did=did), email=False)
    else:
        db().execute("DELETE FROM class_documents WHERE class_id=? AND document_id=?", (cid, did))
    db().commit()
    return redirect(url_for("school.class_page", cid=cid, tab="material"))


# ------------------------------------------------------------------ αξιολόγηση
@bp.post("/tmima/<int:cid>/evaluation")
def evaluation_save(cid):
    own_class(cid)
    period = request.form.get("period", PERIODS[0])
    for s in class_students(cid):
        vals = []
        for key, _ in CRITERIA:
            v = request.form.get(f"{key}_{s['id']}")
            vals.append(int(v) if v and v.isdigit() else None)
        comment = request.form.get(f"comment_{s['id']}", "").strip()
        if not any(vals) and not comment:
            continue
        db().execute("""INSERT INTO evaluations(class_id, student_id, period, participation, consistency,
                        understanding, progress, comment) VALUES (?,?,?,?,?,?,?,?)
                        ON CONFLICT(class_id, student_id, period) DO UPDATE SET participation=excluded.participation,
                        consistency=excluded.consistency, understanding=excluded.understanding,
                        progress=excluded.progress, comment=excluded.comment""",
                     (cid, s["id"], period, *vals, comment))
    db().commit()
    flash("Η αξιολόγηση αποθηκεύτηκε.", "ok")
    return redirect(url_for("school.class_page", cid=cid, tab="evaluation", period=period))


@bp.post("/tmima/<int:cid>/evaluation/suggest/<int:sid>")
def evaluation_suggest(cid, sid):
    """Πρόταση σχολίου αξιολόγησης από το AI, με βάση βαθμούς και παρουσίες."""
    c = own_class(cid)
    st = q1("SELECT * FROM users WHERE id=?", sid)
    rep = student_report(cid, sid)
    grades = "; ".join(f"{r['title']}: {fmt_grade(r['value'])}/{fmt_grade(r['max_value'])}"
                       for r, _ in rep["graded"]) or "χωρίς βαθμούς ακόμη"
    ratings = ", ".join(f"{label} {request.form.get(key) or '–'}/5" for key, label in CRITERIA)
    # Στο AI δεν στέλνεται όνομα μαθητή (ελαχιστοποίηση δεδομένων, GDPR)
    prompt = (f"Γράψε σύντομο (2-3 προτάσεις), θετικό αλλά ειλικρινές σχόλιο αξιολόγησης για μαθητή/τρια "
              f"στο μάθημα {c['subject_name']}, για γονείς και μαθητή. Μη χρησιμοποιήσεις όνομα· γράψε σε δεύτερο "
              "πρόσωπο προς τον/την μαθητή/τρια ή απρόσωπα. "
              f"Βαθμοί: {grades}. Μέσος όρος: {fmt_grade(rep['avg'])}/20. Απουσίες: {rep['counts']['απών']} "
              f"σε {rep['lessons']} μαθήματα. Εκτιμήσεις καθηγητή: {ratings}. "
              f"Σημειώσεις καθηγητή: {request.form.get('notes', '')}. "
              "Ανέφερε ένα δυνατό σημείο και ένα συγκεκριμένο σημείο βελτίωσης. Χωρίς χαιρετισμούς.")
    try:
        text, _ = ai.ask(get_settings(), prompt)
        return jsonify({"ok": True, "text": text.strip()})
    except ai.AIError as e:
        return jsonify({"ok": False, "error": str(e)})


# ================================================================== ειδοποιήσεις (όλοι)
@bp.route("/notifications")
def notifications():
    rows = db().execute("SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 100",
                        (g.user["id"],)).fetchall()
    if request.args.get("readall"):
        db().execute("UPDATE notifications SET read=1 WHERE user_id=?", (g.user["id"],))
        db().commit()
        return redirect(url_for("school.notifications"))
    return render_template("school/notifications.html", rows=rows)


@bp.route("/notifications/<int:nid>")
def notification_open(nid):
    n = q1("SELECT * FROM notifications WHERE id=? AND user_id=?", nid, g.user["id"])
    db().execute("UPDATE notifications SET read=1 WHERE id=?", (nid,))
    db().commit()
    return redirect(n["link"] or url_for("school.notifications"))


# ================================================================== πύλη μαθητή
def student_classes(sid):
    return db().execute("""SELECT c.*, s.name AS subject_name, s.slug, u.full_name AS teacher_name
                           FROM enrollments e JOIN classes c ON c.id=e.class_id JOIN subjects s ON s.id=c.subject_id
                           LEFT JOIN users u ON u.id=c.teacher_id WHERE e.student_id=? ORDER BY s.name, c.name""",
                        (sid,)).fetchall()


def student_in_class(cid):
    if not db().execute("SELECT 1 FROM enrollments WHERE class_id=? AND student_id=?", (cid, g.user["id"])).fetchone():
        abort(403)


@bp.route("/my")
def student_home():
    me = g.user["id"]
    classes = student_classes(me)
    info = {}
    for c in classes:
        pending = db().execute("""SELECT COUNT(*) FROM assignments a WHERE a.class_id=? AND NOT EXISTS
                                  (SELECT 1 FROM submissions s WHERE s.assignment_id=a.id AND s.student_id=?
                                   AND s.submitted IS NOT NULL) AND (a.due IS NULL OR a.due >= date('now'))""",
                               (c["id"], me)).fetchone()[0]
        docs = db().execute("SELECT COUNT(*) FROM class_documents WHERE class_id=?", (c["id"],)).fetchone()[0]
        info[c["id"]] = {"pending": pending, "docs": docs}
    upcoming = db().execute("""SELECT a.*, s.name AS subject_name FROM assignments a
                               JOIN enrollments e ON e.class_id=a.class_id AND e.student_id=?
                               JOIN classes c ON c.id=a.class_id JOIN subjects s ON s.id=c.subject_id
                               WHERE NOT EXISTS (SELECT 1 FROM submissions x WHERE x.assignment_id=a.id
                                     AND x.student_id=? AND x.submitted IS NOT NULL)
                               ORDER BY COALESCE(a.due, '9999') LIMIT 8""", (me, me)).fetchall()
    import comms
    import quiz
    ids = [c["id"] for c in classes]
    tests = [(q, st) for q, st in quiz.student_quizzes(ids, me) if not q["att_status"] and st != "closed"]
    return render_template("school/student_home.html", classes=classes, info=info, upcoming=upcoming,
                           tests=tests, nxt=comms.next_lessons(comms.slots_for(ids)),
                           anns=comms.announcements_for(ids, "students")[:5])


@bp.route("/my/class/<int:cid>")
def student_class(cid):
    student_in_class(cid)
    me = g.user["id"]
    c = q1("""SELECT c.*, s.name AS subject_name, s.slug, u.full_name AS teacher_name FROM classes c
              JOIN subjects s ON s.id=c.subject_id LEFT JOIN users u ON u.id=c.teacher_id WHERE c.id=?""", cid)
    docs = db().execute("""SELECT d.id, d.kind, d.title, cd.published FROM class_documents cd
                           JOIN documents d ON d.id=cd.document_id WHERE cd.class_id=? ORDER BY cd.published DESC""",
                        (cid,)).fetchall()
    assignments = db().execute("""SELECT a.*, s.submitted, s.grade, s.feedback FROM assignments a
                                  LEFT JOIN submissions s ON s.assignment_id=a.id AND s.student_id=?
                                  WHERE a.class_id=? ORDER BY COALESCE(a.due, '9999') DESC, a.id DESC""",
                               (me, cid)).fetchall()
    import comms
    import quiz
    slots = comms.slots_for([cid])
    return render_template("school/student_class.html", c=c, docs=docs, assignments=assignments, fmt=fmt_grade,
                           today=date.today().isoformat(), tests=quiz.student_quizzes([cid], me),
                           anns=comms.announcements_for([cid], "students"), slots=slots, DAYS=comms.DAYS,
                           fmt_dt=quiz.fmt_dt)


def _student_doc(did):
    d = q1("SELECT * FROM documents WHERE id=?", did)
    ok = db().execute("""SELECT 1 FROM class_documents cd JOIN enrollments e ON e.class_id=cd.class_id
                         WHERE cd.document_id=? AND e.student_id=?""", (did, g.user["id"])).fetchone()
    if not ok:
        abort(403)
    return d


@bp.route("/my/doc/<int:did>")
def student_document(did):
    d = _student_doc(did)
    return render_template("school/student_document.html", doc=d)


@bp.route("/my/doc/<int:did>/docx")
def student_document_docx(did):
    d = _student_doc(did)
    buf = render.to_docx(d["content"], get_settings().get("school_name", ""))
    name = re.sub(r'[\\/:*?"<>|]+', "_", d["title"])[:90] + ".docx"
    return send_file(buf, as_attachment=True, download_name=name,
                     mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@bp.route("/my/assignment/<int:aid>", methods=["GET", "POST"])
def student_assignment(aid):
    a = q1("""SELECT a.*, s.name AS subject_name, c.name AS class_name FROM assignments a
              JOIN classes c ON c.id=a.class_id JOIN subjects s ON s.id=c.subject_id WHERE a.id=?""", aid)
    student_in_class(a["class_id"])
    me = g.user["id"]
    sub = db().execute("SELECT * FROM submissions WHERE assignment_id=? AND student_id=?", (aid, me)).fetchone()
    if request.method == "POST":
        if sub and sub["grade"] is not None:
            flash("Η εργασία έχει ήδη βαθμολογηθεί και δεν αλλάζει.", "error")
            return redirect(url_for("school.student_assignment", aid=aid))
        text = request.form.get("text", "").strip()
        f = request.files.get("file")
        filename = stored = None
        if f and f.filename:
            ext = os.path.splitext(f.filename)[1].lower()
            if ext not in (".pdf", ".docx", ".doc", ".txt", ".jpg", ".jpeg", ".png", ".zip", ".py", ".glo"):
                flash("Μη αποδεκτός τύπος αρχείου.", "error")
                return redirect(url_for("school.student_assignment", aid=aid))
            stored = f"{uuid.uuid4().hex}{ext}"
            f.save(os.path.join(SUBMIT_DIR, stored))
            filename = f.filename
        if not text and not filename and not (sub and sub["stored_name"]):
            flash("Γράψε την απάντησή σου ή επισύναψε αρχείο.", "error")
            return redirect(url_for("school.student_assignment", aid=aid))
        if sub:
            db().execute("""UPDATE submissions SET text=?, filename=COALESCE(?, filename),
                            stored_name=COALESCE(?, stored_name), submitted=CURRENT_TIMESTAMP WHERE id=?""",
                         (text, filename, stored, sub["id"]))
        else:
            db().execute("""INSERT INTO submissions(assignment_id, student_id, text, filename, stored_name)
                            VALUES (?,?,?,?,?)""", (aid, me, text, filename, stored))
        c = db().execute("SELECT teacher_id FROM classes WHERE id=?", (a["class_id"],)).fetchone()
        if c and c["teacher_id"]:
            notify(c["teacher_id"], f"Υποβολή εργασίας: {g.user['full_name']}", a["title"],
                   url_for("school.assignment", cid=a["class_id"], aid=aid), email=False)
        db().commit()
        flash("Η εργασία υποβλήθηκε.", "ok")
        return redirect(url_for("school.student_assignment", aid=aid))
    doc = None
    if a["document_id"]:
        doc = db().execute("SELECT id, title FROM documents WHERE id=?", (a["document_id"],)).fetchone()
    return render_template("school/student_assignment.html", a=a, sub=sub, doc=doc, fmt=fmt_grade,
                           late=bool(a["due"] and a["due"] < date.today().isoformat()))


@bp.route("/my/submission/<int:subid>/file")
def student_submission_file(subid):
    s = q1("SELECT * FROM submissions WHERE id=? AND student_id=?", subid, g.user["id"])
    return _send_submission(s)


# ================================================================== πύλη γονέα
def my_children():
    return db().execute("""SELECT u.* FROM parent_links pl JOIN users u ON u.id=pl.student_id
                           WHERE pl.parent_id=? ORDER BY u.full_name""", (g.user["id"],)).fetchall()


@bp.route("/parent")
def parent_home():
    kids = my_children()
    if len(kids) == 1:
        return redirect(url_for("school.parent_child", sid=kids[0]["id"]))
    summary = {}
    for k in kids:
        reps = [student_report(c["id"], k["id"]) for c in student_classes(k["id"])]
        avgs = [r["avg"] for r in reps if r["avg"] is not None]
        summary[k["id"]] = {"avg": sum(avgs) / len(avgs) if avgs else None,
                            "absences": sum(r["counts"]["απών"] for r in reps), "classes": len(reps)}
    return render_template("school/parent_home.html", kids=kids, summary=summary, fmt=fmt_grade)


@bp.route("/parent/child/<int:sid>")
def parent_child(sid):
    kids = my_children()
    child = next((k for k in kids if k["id"] == sid), None)
    if child is None:
        abort(403)
    classes = student_classes(sid)
    reports = [(c, student_report(c["id"], sid)) for c in classes]
    import comms
    import finance
    ids = [c["id"] for c in classes]
    fb = finance.balances([sid])[sid]
    return render_template("school/parent_child.html", child=child, kids=kids, reports=reports, fmt=fmt_grade,
                           CRITERIA=CRITERIA, STATUS_SHORT=STATUS_SHORT, anns=comms.announcements_for(ids, "parents"),
                           nxt=comms.next_lessons(comms.slots_for(ids), 4), fb=fb, money=finance.money)


def init_app(app):
    app.register_blueprint(bp)


# ================================================================== εγγραφή με QR / κωδικό
import secrets as _secrets
import socket as _socket

import qr as _qr

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def ensure_join_code(cid, regenerate=False):
    row = db().execute("SELECT join_code FROM classes WHERE id=?", (cid,)).fetchone()
    if row["join_code"] and not regenerate:
        return row["join_code"]
    while True:
        code = "".join(_secrets.choice(CODE_ALPHABET) for _ in range(6))
        if not db().execute("SELECT 1 FROM classes WHERE join_code=?", (code,)).fetchone():
            break
    db().execute("UPDATE classes SET join_code=? WHERE id=?", (code, cid))
    db().commit()
    return code


def pretty_code(code):
    return f"{code[:3]}-{code[3:]}" if code else ""


def lan_suggestion():
    ip = lan_ip()
    if not ip:
        return None
    port = request.host.rsplit(":", 1)[1] if ":" in request.host else "80"
    return f"http://{ip}:{port}"


def lan_ip():
    """Η τοπική IP του υπολογιστή στο δίκτυο (για πρόταση δημόσιας διεύθυνσης)."""
    try:
        s = _socket.socket(_socket.AF_INET, _socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return None


def base_url():
    pub = (get_settings().get("public_url") or "").strip().rstrip("/")
    return pub or request.host_url.rstrip("/")


def join_url(code):
    return f"{base_url()}/join/{code}"


def is_local_url(url):
    return any(h in url for h in ("://127.", "://localhost", "://0.0.0.0", "://[::1]"))


@bp.route("/tmima/<int:cid>/qr")
def class_qr(cid):
    """Εκτυπώσιμη αφίσα με το QR εγγραφής του τμήματος."""
    c = own_class(cid)
    code = ensure_join_code(cid)
    url = join_url(code)
    return render_template("school/qr_poster.html", c=c, code=pretty_code(code), url=url,
                           qr_svg=_qr.svg(url, size=420), local=is_local_url(url))


@bp.route("/tmima/<int:cid>/qr.svg")
def class_qr_svg(cid):
    own_class(cid)
    code = ensure_join_code(cid)
    return _qr.svg(join_url(code), size=600), 200, {"Content-Type": "image/svg+xml",
                                                    "Content-Disposition": f'inline; filename="qr-tmima-{cid}.svg"'}


@bp.post("/tmima/<int:cid>/join-settings")
def join_settings(cid):
    own_class(cid)
    act = request.form.get("act")
    if act == "regenerate":
        ensure_join_code(cid, regenerate=True)
        flash("Δημιουργήθηκε νέος κωδικός. Το παλιό QR δεν ισχύει πια.", "ok")
    elif act in ("open", "close"):
        db().execute("UPDATE classes SET join_open=? WHERE id=?", (1 if act == "open" else 0, cid))
        db().commit()
        flash("Οι εγγραφές με QR " + ("άνοιξαν." if act == "open" else "έκλεισαν."), "ok")
    return redirect(url_for("school.class_page", cid=cid, tab="students"))


def _clean_code(raw):
    return "".join(ch for ch in (raw or "").upper() if ch.isalnum())


@bp.route("/join", methods=["GET", "POST"])
def join_form():
    """Πληκτρολόγηση κωδικού τμήματος (εναλλακτικά του QR)."""
    if request.method == "POST":
        code = _clean_code(request.form.get("code"))
        if code:
            return redirect(url_for("school.join", code=code))
        flash("Γράψε τον κωδικό του τμήματος.", "error")
    return render_template("school/join.html", c=None, code="")


@bp.route("/join/<code>", methods=["GET", "POST"])
def join(code):
    code = _clean_code(code)
    c = db().execute("""SELECT c.*, s.name AS subject_name, s.grade, u.full_name AS teacher_name
                        FROM classes c JOIN subjects s ON s.id=c.subject_id LEFT JOIN users u ON u.id=c.teacher_id
                        WHERE c.join_code=?""", (code,)).fetchone()
    if c is None:
        flash("Δεν βρέθηκε τμήμα με αυτόν τον κωδικό. Έλεγξε τον κωδικό ή ζήτα νέο QR από τον καθηγητή.", "error")
        return render_template("school/join.html", c=None, code=pretty_code(code)), 404
    if g.user["role"] != "student":
        return render_template("school/join.html", c=c, code=pretty_code(code), wrong_role=True)
    enrolled = db().execute("SELECT 1 FROM enrollments WHERE class_id=? AND student_id=?",
                            (c["id"], g.user["id"])).fetchone() is not None
    if request.method == "POST" and not enrolled:
        if not c["join_open"]:
            flash("Οι εγγραφές σε αυτό το τμήμα είναι κλειστές. Μίλησε με τον καθηγητή σου.", "error")
            return redirect(url_for("school.join", code=code))
        db().execute("INSERT OR IGNORE INTO enrollments(class_id, student_id) VALUES (?,?)", (c["id"], g.user["id"]))
        if c["teacher_id"]:
            notify(c["teacher_id"], f"Νέα εγγραφή στο {c['name']}: {g.user['full_name']}",
                   f"Ο/Η {g.user['full_name']} ({g.user['username']}) γράφτηκε μέσω QR στο τμήμα "
                   f"{c['name']} ({c['subject_name']}).",
                   url_for("school.class_page", cid=c["id"], tab="students"), email=False)
        db().commit()
        flash(f"Γράφτηκες στο τμήμα {c['name']} – {c['subject_name']}!", "ok")
        return redirect(url_for("school.student_class", cid=c["id"]))
    return render_template("school/join.html", c=c, code=pretty_code(code), enrolled=enrolled)

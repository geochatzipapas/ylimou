"""Επικοινωνία & οργάνωση: εβδομαδιαίο πρόγραμμα, ανακοινώσεις, μηνύματα γονέα ↔ καθηγητή."""
import re
from datetime import date

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from db import get_db
from school import TABS, class_students, my_children, notify, own_class, parents_of, q1, student_classes

bp = Blueprint("comms", __name__)
DAYS = ["Δευτέρα", "Τρίτη", "Τετάρτη", "Πέμπτη", "Παρασκευή", "Σάββατο", "Κυριακή"]
AUDIENCE = {"all": "Μαθητές & γονείς", "students": "Μόνο μαθητές", "parents": "Μόνο γονείς"}
TIME_RE = re.compile(r"^([01]?\d|2[0-3])[:.]([0-5]\d)$")


def db():
    return get_db()


def norm_time(v):
    m = TIME_RE.match((v or "").strip())
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else None


# ------------------------------------------------------------------ πρόγραμμα
def slots_for(class_ids):
    if not class_ids:
        return []
    ph = ",".join("?" * len(class_ids))
    return db().execute(f"""SELECT sc.*, c.name AS class_name, s.name AS subject_name, u.full_name AS teacher_name
            FROM schedule sc JOIN classes c ON c.id=sc.class_id JOIN subjects s ON s.id=c.subject_id
            LEFT JOIN users u ON u.id=c.teacher_id WHERE sc.class_id IN ({ph})
            ORDER BY sc.weekday, sc.start""", class_ids).fetchall()


def week_grid(slots):
    """Ημέρες με τα μαθήματά τους (εμφανίζονται μόνο όσες έχουν μάθημα, εκτός Δευ–Παρ)."""
    days = []
    for i, name in enumerate(DAYS):
        items = [s for s in slots if s["weekday"] == i]
        if items or i < 5:
            days.append({"i": i, "name": name, "slots": items, "today": i == date.today().weekday()})
    return days


def next_lessons(slots, n=3):
    """Τα επόμενα μαθήματα από σήμερα (για την αρχική σελίδα)."""
    from datetime import datetime
    now = datetime.now()
    wd, hm = now.weekday(), now.strftime("%H:%M")
    def key(s):
        d = (s["weekday"] - wd) % 7
        if d == 0 and s["end"] < hm:
            d = 7
        return (d, s["start"])
    out = []
    for s in sorted(slots, key=key)[:n]:
        d = key(s)[0]
        out.append({"s": s, "when": "Σήμερα" if d == 0 else "Αύριο" if d == 1 else DAYS[s["weekday"]]})
    return out


@bp.route("/tmima/<int:cid>/schedule", methods=["GET", "POST"])
def schedule(cid):
    c = own_class(cid)
    if request.method == "POST":
        if request.form.get("delete"):
            db().execute("DELETE FROM schedule WHERE id=? AND class_id=?", (request.form.get("delete", type=int), cid))
            db().commit()
            flash("Η ώρα διαγράφηκε.", "ok")
            return redirect(url_for("comms.schedule", cid=cid))
        days = [int(d) for d in request.form.getlist("weekday") if d.isdigit() and 0 <= int(d) <= 6]
        start, end = norm_time(request.form.get("start")), norm_time(request.form.get("end"))
        if not days or not start or not end or end <= start:
            flash("Διάλεξε ημέρα και σωστές ώρες (π.χ. 17:00 – 18:30).", "error")
            return redirect(url_for("comms.schedule", cid=cid))
        room = request.form.get("room", "").strip()
        # προειδοποίηση για επικάλυψη με άλλο τμήμα του ίδιου καθηγητή
        for d in days:
            clash = db().execute("""SELECT c.name FROM schedule sc JOIN classes c ON c.id=sc.class_id
                    WHERE c.teacher_id=? AND sc.weekday=? AND sc.start < ? AND sc.end > ?""",
                                 (c["teacher_id"], d, end, start)).fetchone()
            if clash:
                flash(f"Προσοχή: {DAYS[d]} {start}–{end} συμπίπτει με το τμήμα «{clash['name']}».", "error")
            db().execute("INSERT INTO schedule(class_id, weekday, start, end, room) VALUES (?,?,?,?,?)",
                         (cid, d, start, end, room))
        db().commit()
        flash("Προστέθηκε στο πρόγραμμα.", "ok")
        return redirect(url_for("comms.schedule", cid=cid))
    slots = slots_for([cid])
    return render_template("comms/schedule.html", c=c, tab="schedule", tabs=TABS, students=class_students(cid),
                           slots=slots, days=week_grid(slots), DAYS=DAYS)


@bp.route("/programma")
def week():
    """Εβδομαδιαίο πρόγραμμα για κάθε ρόλο."""
    u = g.user
    kids, child = [], None
    if u["role"] == "student":
        ids = [c["id"] for c in student_classes(u["id"])]
    elif u["role"] == "parent":
        kids = my_children()
        sid = request.args.get("child", type=int) or (kids[0]["id"] if kids else None)
        child = next((k for k in kids if k["id"] == sid), None)
        ids = [c["id"] for c in student_classes(child["id"])] if child else []
    else:
        q = "SELECT id FROM classes" + ("" if u["is_admin"] and request.args.get("all") else " WHERE teacher_id=?")
        ids = [r["id"] for r in db().execute(q, () if "WHERE" not in q else (u["id"],))]
    slots = slots_for(ids)
    return render_template("comms/week.html", days=week_grid(slots), slots=slots, kids=kids, child=child)


# ------------------------------------------------------------------ ανακοινώσεις
def announcements_for(class_ids, audience):
    if not class_ids:
        return []
    ph = ",".join("?" * len(class_ids))
    return db().execute(f"""SELECT a.*, c.name AS class_name, s.name AS subject_name, u.full_name AS author
            FROM announcements a JOIN classes c ON c.id=a.class_id JOIN subjects s ON s.id=c.subject_id
            LEFT JOIN users u ON u.id=a.author_id
            WHERE a.class_id IN ({ph}) AND a.audience IN ('all', ?)
            ORDER BY a.pinned DESC, a.id DESC LIMIT 30""", [*class_ids, audience]).fetchall()


@bp.route("/tmima/<int:cid>/announcements", methods=["GET", "POST"])
def announcements(cid):
    c = own_class(cid)
    if request.method == "POST":
        if request.form.get("delete"):
            db().execute("DELETE FROM announcements WHERE id=? AND class_id=?",
                         (request.form.get("delete", type=int), cid))
            db().commit()
            flash("Η ανακοίνωση διαγράφηκε.", "ok")
            return redirect(url_for("comms.announcements", cid=cid))
        if request.form.get("pin"):
            db().execute("UPDATE announcements SET pinned=1-pinned WHERE id=? AND class_id=?",
                         (request.form.get("pin", type=int), cid))
            db().commit()
            return redirect(url_for("comms.announcements", cid=cid))
        title = request.form.get("title", "").strip()
        body = request.form.get("body", "").strip()
        aud = request.form.get("audience", "all")
        if not title or aud not in AUDIENCE:
            flash("Γράψε τίτλο ανακοίνωσης.", "error")
            return redirect(url_for("comms.announcements", cid=cid))
        db().execute("""INSERT INTO announcements(class_id, author_id, title, body, audience, pinned, created)
                        VALUES (?,?,?,?,?,?,datetime('now','localtime'))""", (cid, g.user["id"], title, body, aud,
                                                  1 if request.form.get("pinned") else 0))
        email = bool(request.form.get("email"))
        n = 0
        for s in class_students(cid):
            if aud in ("all", "students"):
                notify(s["id"], f"📣 {c['subject_name']}: {title}", body[:200],
                       url_for("school.student_class", cid=cid), email=email)
                n += 1
            if aud in ("all", "parents"):
                for p in parents_of(s["id"]):
                    notify(p["id"], f"📣 {c['subject_name']} ({c['name']}): {title}", body[:200],
                           url_for("school.parent_child", sid=s["id"]), email=email)
                    n += 1
        db().commit()
        flash(f"Η ανακοίνωση δημοσιεύτηκε και στάλθηκαν {n} ειδοποιήσεις.", "ok")
        return redirect(url_for("comms.announcements", cid=cid))
    items = db().execute("""SELECT a.*, u.full_name AS author FROM announcements a LEFT JOIN users u ON u.id=a.author_id
                            WHERE a.class_id=? ORDER BY a.pinned DESC, a.id DESC""", (cid,)).fetchall()
    return render_template("comms/announcements.html", c=c, tab="announcements", tabs=TABS,
                           students=class_students(cid), items=items, AUDIENCE=AUDIENCE)


# ------------------------------------------------------------------ μηνύματα
def _no_students():
    if g.user["role"] == "student":
        abort(403)


def my_threads():
    u = g.user
    col = "parent_id" if u["role"] == "parent" else "teacher_id"
    return db().execute(f"""SELECT t.*, tu.full_name AS teacher_name, pu.full_name AS parent_name,
            su.full_name AS student_name,
            (SELECT COUNT(*) FROM messages m WHERE m.thread_id=t.id AND m.read=0 AND m.sender_id<>?) AS unread,
            (SELECT body FROM messages m WHERE m.thread_id=t.id ORDER BY m.id DESC LIMIT 1) AS last
            FROM threads t JOIN users tu ON tu.id=t.teacher_id JOIN users pu ON pu.id=t.parent_id
            LEFT JOIN users su ON su.id=t.student_id WHERE t.{col}=? ORDER BY t.updated DESC""",
                        (u["id"], u["id"])).fetchall()


def unread_messages(user):
    if user is None or user["role"] == "student":
        return 0
    col = "parent_id" if user["role"] == "parent" else "teacher_id"
    return db().execute(f"""SELECT COUNT(*) FROM messages m JOIN threads t ON t.id=m.thread_id
                            WHERE t.{col}=? AND m.read=0 AND m.sender_id<>?""", (user["id"], user["id"])).fetchone()[0]


def contacts():
    """Με ποιους μπορεί να ξεκινήσει συζήτηση ο χρήστης: (teacher_id, parent_id, student_id, label)."""
    u = g.user
    out = []
    if u["role"] == "parent":
        for k in my_children():
            seen = set()
            for c in student_classes(k["id"]):
                if c["teacher_id"] and c["teacher_id"] not in seen:
                    seen.add(c["teacher_id"])
                    out.append((c["teacher_id"], u["id"], k["id"],
                                f"{c['teacher_name']} – {c['subject_name']} (για: {k['full_name']})"))
    else:
        q = """SELECT DISTINCT st.id AS sid, st.full_name AS sname, pl.parent_id, pu.full_name AS pname
               FROM classes c JOIN enrollments e ON e.class_id=c.id JOIN users st ON st.id=e.student_id
               JOIN parent_links pl ON pl.student_id=st.id JOIN users pu ON pu.id=pl.parent_id
               WHERE c.teacher_id=? ORDER BY st.full_name"""
        for r in db().execute(q, (u["id"],)):
            out.append((u["id"], r["parent_id"], r["sid"], f"{r['pname']} (γονέας: {r['sname']})"))
    return out


@bp.route("/minimata")
def threads():
    _no_students()
    return render_template("comms/threads.html", threads=my_threads(), contacts=contacts(),
                           pre=request.args.get("student", type=int))


@bp.post("/minimata/new")
def thread_new():
    _no_students()
    key = request.form.get("to", "")
    allowed = {f"{t}:{p}:{s}": (t, p, s) for t, p, s, _ in contacts()}
    body = request.form.get("body", "").strip()
    subject = request.form.get("subject", "").strip() or "Μήνυμα"
    if key not in allowed or not body:
        flash("Διάλεξε παραλήπτη και γράψε μήνυμα.", "error")
        return redirect(url_for("comms.threads"))
    t, p, s = allowed[key]
    tid = db().execute("""INSERT INTO threads(teacher_id, parent_id, student_id, subject, updated)
                          VALUES (?,?,?,?,datetime('now','localtime'))""",
                       (t, p, s, subject)).lastrowid
    _post(tid, t, p, body, subject)
    return redirect(url_for("comms.thread", tid=tid))


def _post(tid, teacher_id, parent_id, body, subject):
    db().execute("""INSERT INTO messages(thread_id, sender_id, body, created)
                    VALUES (?,?,?,datetime('now','localtime'))""", (tid, g.user["id"], body[:5000]))
    db().execute("UPDATE threads SET updated=datetime('now','localtime') WHERE id=?", (tid,))
    other = parent_id if g.user["id"] == teacher_id else teacher_id
    notify(other, f"✉️ Μήνυμα από {g.user['full_name']}", f"{subject}: {body[:150]}",
           url_for("comms.thread", tid=tid), email=True)
    db().commit()


def _thread(tid):
    t = q1("""SELECT t.*, tu.full_name AS teacher_name, pu.full_name AS parent_name, su.full_name AS student_name
              FROM threads t JOIN users tu ON tu.id=t.teacher_id JOIN users pu ON pu.id=t.parent_id
              LEFT JOIN users su ON su.id=t.student_id WHERE t.id=?""", tid)
    if g.user["id"] not in (t["teacher_id"], t["parent_id"]):
        abort(403)
    return t


@bp.route("/minimata/<int:tid>", methods=["GET", "POST"])
def thread(tid):
    _no_students()
    t = _thread(tid)
    if request.method == "POST":
        body = request.form.get("body", "").strip()
        if body:
            _post(tid, t["teacher_id"], t["parent_id"], body, t["subject"])
        return redirect(url_for("comms.thread", tid=tid) + "#end")
    db().execute("UPDATE messages SET read=1 WHERE thread_id=? AND sender_id<>?", (tid, g.user["id"]))
    db().commit()
    msgs = db().execute("""SELECT m.*, u.full_name AS sender FROM messages m LEFT JOIN users u ON u.id=m.sender_id
                           WHERE m.thread_id=? ORDER BY m.id""", (tid,)).fetchall()
    return render_template("comms/thread.html", t=t, msgs=msgs)


def init_app(app):
    app.register_blueprint(bp)

    @app.context_processor
    def inject_messages():
        return {"msg_unread": unread_messages(getattr(g, "user", None))}

"""Ημερολόγιο διαγωνισμάτων: διαγωνίσματα, τεστ (και online), προφορικά, προθεσμίες εργασιών.

- Κάθε ρόλος βλέπει τα δικά του: ο καθηγητής τα τμήματά του, ο μαθητής τα μαθήματά του, ο γονέας του παιδιού του.
- Προειδοποίηση φόρτου: αν ένας μαθητής έχει 3+ διαγωνίσματα/τεστ την ίδια εβδομάδα (σε όλα του τα μαθήματα).
- Συνδρομή .ics για το ημερολόγιο του κινητού (Google / Apple / Outlook).
"""
import calendar as pycal
import secrets
from datetime import date, datetime, timedelta, timezone

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, url_for

from db import get_db, get_settings
from school import my_children, notify, own_class, student_classes

bp = Blueprint("cal", __name__)
OVERLOAD = 3                     # διαγωνίσματα/τεστ ανά εβδομάδα από τα οποία προειδοποιούμε
HEAVY = {"διαγώνισμα", "τεστ", "online τεστ"}
KIND_ICON = {"διαγώνισμα": "📝", "τεστ": "✏️", "online τεστ": "🧪", "εργασία": "📎", "προφορικό": "🗣", "online": "🎥"}
DAYS = ["Δευ", "Τρι", "Τετ", "Πεμ", "Παρ", "Σαβ", "Κυρ"]
MONTHS = ["Ιανουάριος", "Φεβρουάριος", "Μάρτιος", "Απρίλιος", "Μάιος", "Ιούνιος", "Ιούλιος", "Αύγουστος",
          "Σεπτέμβριος", "Οκτώβριος", "Νοέμβριος", "Δεκέμβριος"]


def db():
    return get_db()


def _d(v):
    if not v:
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def events(class_ids, start, end, role="teacher"):
    """Λίστα γεγονότων {date, kind, title, subject, class_name, class_id, link, heavy}."""
    if not class_ids:
        return []
    ph = ",".join("?" * len(class_ids))
    out = []
    base = f"""FROM classes c JOIN subjects s ON s.id=c.subject_id WHERE c.id IN ({ph})"""
    for r in db().execute(f"""SELECT a.*, s.name AS subject_name, c.name AS class_name FROM assessments a
            JOIN classes c ON c.id=a.class_id JOIN subjects s ON s.id=c.subject_id
            WHERE a.class_id IN ({ph}) AND a.assignment_id IS NULL AND a.date BETWEEN ? AND ?
            AND a.id NOT IN (SELECT assessment_id FROM quizzes WHERE assessment_id IS NOT NULL)""",
                          [*class_ids, start.isoformat(), end.isoformat()]):
        link = (url_for("school.class_page", cid=r["class_id"], tab="grades") if role == "teacher" else
                url_for("school.student_class", cid=r["class_id"]) if role == "student" else None)
        out.append({"date": _d(r["date"]), "kind": r["kind"], "title": r["title"], "subject": r["subject_name"],
                    "class_name": r["class_name"], "class_id": r["class_id"], "link": link, "uid": f"a{r['id']}"})
    for r in db().execute(f"""SELECT q.*, s.name AS subject_name, c.name AS class_name FROM quizzes q
            JOIN classes c ON c.id=q.class_id JOIN subjects s ON s.id=c.subject_id
            WHERE q.class_id IN ({ph}) AND q.owner_id IS NULL {'' if role == 'teacher' else 'AND q.published=1'}""",
                          class_ids):
        d = _d(r["closes"]) or _d(r["opens"]) or _d(r["created"])
        if not d or not (start <= d <= end):
            continue
        link = (url_for("quiz.edit", cid=r["class_id"], qzid=r["id"]) if role == "teacher" else
                url_for("quiz.student_take", qzid=r["id"]) if role == "student" else None)
        out.append({"date": d, "kind": "online τεστ", "title": r["title"] + ("" if r["published"] else " (πρόχειρο)"),
                    "subject": r["subject_name"], "class_name": r["class_name"], "class_id": r["class_id"],
                    "link": link, "uid": f"q{r['id']}"})
    for r in db().execute(f"""SELECT a.*, s.name AS subject_name, c.name AS class_name FROM assignments a
            JOIN classes c ON c.id=a.class_id JOIN subjects s ON s.id=c.subject_id
            WHERE a.class_id IN ({ph}) AND a.due BETWEEN ? AND ?""", [*class_ids, start.isoformat(), end.isoformat()]):
        link = (url_for("school.assignment", cid=r["class_id"], aid=r["id"]) if role == "teacher" else
                url_for("school.student_assignment", aid=r["id"]) if role == "student" else None)
        out.append({"date": _d(r["due"]), "kind": "εργασία", "title": r["title"], "subject": r["subject_name"],
                    "class_name": r["class_name"], "class_id": r["class_id"], "link": link, "uid": f"h{r['id']}"})
    kinds = "('lesson','parents')" if role != "student" else "('lesson')"
    for r in db().execute(f"""SELECT m.*, s.name AS subject_name, c.name AS class_name FROM meetings m
            JOIN classes c ON c.id=m.class_id JOIN subjects s ON s.id=c.subject_id
            WHERE m.class_id IN ({ph}) AND m.kind IN {kinds} AND substr(m.starts,1,10) BETWEEN ? AND ?""",
                          [*class_ids, start.isoformat(), end.isoformat()]):
        out.append({"date": _d(r["starts"]), "kind": "online", "title": f"{r['starts'][11:16]} {r['title']}",
                    "subject": r["subject_name"], "class_name": r["class_name"], "class_id": r["class_id"],
                    "link": url_for("meet.room", mid=r["id"]), "uid": f"m{r['id']}"})
    for e in out:
        e["heavy"] = e["kind"] in HEAVY
        e["icon"] = KIND_ICON.get(e["kind"], "📌")
    return sorted([e for e in out if e["date"]], key=lambda e: (e["date"], e["subject"]))


def week_start(d):
    return d - timedelta(days=d.weekday())


def overloads(student_ids, start, end):
    """{(student_id, εβδομάδα): [γεγονότα]} για όσους έχουν OVERLOAD+ διαγωνίσματα/τεστ την ίδια εβδομάδα."""
    out = {}
    for sid in student_ids:
        ids = [c["id"] for c in student_classes(sid)]
        per_week = {}
        for e in events(ids, start, end, "student"):
            if e["heavy"]:
                per_week.setdefault(week_start(e["date"]), []).append(e)
        for wk, evs in per_week.items():
            if len(evs) >= OVERLOAD:
                out[(sid, wk)] = evs
    return out


def overload_warning(class_id, day):
    """Μήνυμα προειδοποίησης όταν ο καθηγητής βάζει διαγώνισμα σε εβδομάδα που είναι ήδη φορτωμένη."""
    d = _d(day)
    if not d:
        return None
    ws = week_start(d)
    students = [r["student_id"] for r in db().execute("SELECT student_id FROM enrollments WHERE class_id=?",
                                                      (class_id,))]
    hits = overloads(students, ws, ws + timedelta(days=6))
    if not hits:
        return None
    names = {r["id"]: r["full_name"] for r in db().execute(
        f"SELECT id, full_name FROM users WHERE id IN ({','.join('?' * len(hits))})", [k[0] for k in hits])}
    who = ", ".join(sorted(names.get(k[0], "?") for k in hits)[:4])
    n = max(len(v) for v in hits.values())
    return (f"⚠ Την εβδομάδα {ws.strftime('%d/%m')}–{(ws + timedelta(days=6)).strftime('%d/%m')} "
            f"{len(hits)} μαθητές έχουν ήδη {n} διαγωνίσματα/τεστ ({who}{'…' if len(hits) > 4 else ''}).")


def scope():
    """(class_ids, ρόλος για links, μαθητές για έλεγχο φόρτου, παιδιά, επιλεγμένο παιδί)"""
    u = g.user
    if u["role"] == "student":
        return [c["id"] for c in student_classes(u["id"])], "student", [u["id"]], [], None
    if u["role"] == "parent":
        kids = my_children()
        sid = request.args.get("child", type=int) or (kids[0]["id"] if kids else None)
        child = next((k for k in kids if k["id"] == sid), None)
        if not child:
            return [], "parent", [], kids, None
        return [c["id"] for c in student_classes(child["id"])], "parent", [child["id"]], kids, child
    rows = db().execute("SELECT id FROM classes" + ("" if u["is_admin"] and request.args.get("all") else
                                                    " WHERE teacher_id=?"),
                        () if u["is_admin"] and request.args.get("all") else (u["id"],)).fetchall()
    ids = [r["id"] for r in rows]
    students = [r["student_id"] for r in db().execute(
        f"SELECT DISTINCT student_id FROM enrollments WHERE class_id IN ({','.join('?' * len(ids))})", ids)] if ids else []
    return ids, "teacher", students, [], None


@bp.route("/imerologio", methods=["GET", "POST"])
def calendar():
    u = g.user
    if request.method == "POST":          # καθηγητής: γρήγορος προγραμματισμός διαγωνίσματος
        if u["role"] != "teacher":
            abort(403)
        cid = request.form.get("class_id", type=int)
        c = own_class(cid)
        title, day = request.form.get("title", "").strip(), request.form.get("date")
        if not title or not _d(day):
            flash("Γράψε τίτλο και ημερομηνία.", "error")
        else:
            kind = request.form.get("kind", "διαγώνισμα")
            db().execute("INSERT INTO assessments(class_id, title, kind, max_value, date) VALUES (?,?,?,?,?)",
                         (cid, title, kind, float(request.form.get("max_value") or 20), day))
            if request.form.get("notify"):
                from school import class_students, parents_of
                for s in class_students(cid):
                    msg = f"{c['subject_name']} · {_d(day).strftime('%d/%m/%Y')}"
                    notify(s["id"], f"📅 {kind.capitalize()}: {title}", msg, url_for("cal.calendar"), email=False)
                    for p in parents_of(s["id"]):
                        notify(p["id"], f"📅 {kind.capitalize()} {s['full_name']}: {title}", msg,
                               url_for("cal.calendar", child=s["id"]), email=False)
            db().commit()
            w = overload_warning(cid, day)
            flash(f"Προστέθηκε: {title} ({_d(day).strftime('%d/%m')}).", "ok")
            if w:
                flash(w, "error")
        return redirect(url_for("cal.calendar", m=(day or "")[:7]))

    ids, role, students, kids, child = scope()
    try:
        y, m = (int(x) for x in request.args.get("m", "").split("-"))
        first = date(y, m, 1)
    except ValueError:
        first = date.today().replace(day=1)
    last = first.replace(day=pycal.monthrange(first.year, first.month)[1])
    gstart, gend = week_start(first), week_start(last) + timedelta(days=6)
    evs = events(ids, gstart, gend, role)
    by_day = {}
    for e in evs:
        by_day.setdefault(e["date"], []).append(e)
    over = overloads(students, gstart, gend)
    week_warn = {}
    names = {}
    if over:
        names = {r["id"]: r["full_name"] for r in db().execute(
            f"SELECT id, full_name FROM users WHERE id IN ({','.join('?' * len(over))})", [k[0] for k in over])}
    for (sid, wk), v in over.items():
        week_warn.setdefault(wk, []).append((names.get(sid, ""), len(v)))
    weeks, d = [], gstart
    while d <= gend:
        weeks.append({"start": d, "days": [d + timedelta(days=i) for i in range(7)], "warn": week_warn.get(d)})
        d += timedelta(days=7)
    today = date.today()
    upcoming = events(ids, today, today + timedelta(days=30), role)
    prev_m = (first - timedelta(days=1)).strftime("%Y-%m")
    next_m = (last + timedelta(days=1)).strftime("%Y-%m")
    my_classes = []
    if role == "teacher":
        my_classes = db().execute("""SELECT c.id, c.name, s.name AS subject_name FROM classes c
                                     JOIN subjects s ON s.id=c.subject_id WHERE c.teacher_id=? ORDER BY s.name""",
                                  (u["id"],)).fetchall()
    return render_template("cal/calendar.html", weeks=weeks, by_day=by_day, first=first, today=today,
                           MONTH=MONTHS[first.month - 1], DAYS=DAYS, prev_m=prev_m, next_m=next_m, kids=kids,
                           child=child, upcoming=upcoming, my_classes=my_classes, OVERLOAD=OVERLOAD,
                           ics_url=_ics_url(u), role=role, KIND_ICON=KIND_ICON)


# ------------------------------------------------------------------ συνδρομή .ics
def _ics_url(u):
    tok = db().execute("SELECT cal_token FROM users WHERE id=?", (u["id"],)).fetchone()[0]
    if not tok:
        return None
    base = (get_settings().get("public_url") or request.host_url).rstrip("/")
    return f"{base}{url_for('cal.ics', token=tok)}"


@bp.post("/imerologio/sync")
def ics_link():
    db().execute("UPDATE users SET cal_token=? WHERE id=?", (secrets.token_urlsafe(24), g.user["id"]))
    db().commit()
    flash("Δημιουργήθηκε νέος σύνδεσμος συγχρονισμού (ο παλιός, αν υπήρχε, δεν ισχύει πια).", "ok")
    return redirect(url_for("cal.calendar") + "#sync")


def _esc(s):
    return str(s).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


@bp.route("/imerologio/<token>.ics")
def ics(token):
    u = db().execute("SELECT * FROM users WHERE cal_token=? AND active=1", (token,)).fetchone()
    if not u or len(token) < 20:
        abort(404)
    g.user = u
    today = date.today()
    if u["role"] == "student":
        ids, role = [c["id"] for c in student_classes(u["id"])], "student"
    elif u["role"] == "parent":
        ids, role = [], "parent"
        for k in db().execute("SELECT student_id FROM parent_links WHERE parent_id=?", (u["id"],)):
            ids += [c["id"] for c in student_classes(k["student_id"])]
    else:
        ids, role = [r["id"] for r in db().execute("SELECT id FROM classes WHERE teacher_id=?", (u["id"],))], "teacher"
    school = get_settings().get("school_name") or "ΎληΜου"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//ΎληΜου//EL", "CALSCALE:GREGORIAN",
             f"X-WR-CALNAME:{_esc(school)} – διαγωνίσματα", "X-WR-TIMEZONE:Europe/Athens"]
    for e in events(sorted(set(ids)), today - timedelta(days=60), today + timedelta(days=365), role):
        d = e["date"]
        lines += ["BEGIN:VEVENT", f"UID:{e['uid']}-{d.isoformat()}@ylimou", f"DTSTAMP:{stamp}",
                  f"DTSTART;VALUE=DATE:{d.strftime('%Y%m%d')}",
                  f"DTEND;VALUE=DATE:{(d + timedelta(days=1)).strftime('%Y%m%d')}",
                  f"SUMMARY:{_esc(e['icon'] + ' ' + e['subject'] + ': ' + e['title'])}",
                  f"DESCRIPTION:{_esc(e['kind'].capitalize() + ' · ' + e['class_name'])}",
                  "BEGIN:VALARM", "ACTION:DISPLAY", "TRIGGER:-PT15H", f"DESCRIPTION:{_esc(e['title'])}", "END:VALARM",
                  "END:VEVENT"]
    lines.append("END:VCALENDAR")
    # γραμμές έως 75 οκτάδες (RFC 5545)
    folded = []
    for line in lines:
        b = line.encode()
        while len(b) > 74:
            cut = 74
            while (b[cut] & 0xC0) == 0x80:
                cut -= 1
            folded.append(b[:cut].decode())
            b = b" " + b[cut:]
        folded.append(b.decode())
    return Response("\r\n".join(folded) + "\r\n", mimetype="text/calendar",
                    headers={"Content-Disposition": "inline; filename=ylimou.ics", "Cache-Control": "no-cache"})


def init_app(app):
    app.register_blueprint(bp)

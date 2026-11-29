"""Βιντεοκλήσεις με Jitsi: online μαθήματα τμημάτων, ενημερώσεις γονέων, ατομικά ραντεβού γονέα–καθηγητή.

Τρόποι λειτουργίας (Ρυθμίσεις → Βιντεοκλήσεις):
- public: meet.jit.si — δωρεάν, ανοίγει σε νέα καρτέλα/εφαρμογή Jitsi (η ενσωμάτωση εκεί κόβεται στα 5 λεπτά).
- jaas:   Jitsi as a Service (8x8.vc) — ενσωματωμένο, υπογραφή JWT RS256 με το κλειδί σου.
- self:   δικός σου Jitsi server — ενσωματωμένο, προαιρετικά με JWT HS256 (app id/secret).
"""
import base64
import hashlib
import hmac
import json
import secrets
import time
from datetime import date, datetime, timedelta

from flask import Blueprint, abort, flash, g, jsonify, make_response, redirect, render_template, request, url_for

from db import get_db, get_settings

bp = Blueprint("meet", __name__)
KINDS = {"lesson": "🎥 Online μάθημα", "parents": "👪 Ενημέρωση γονέων τμήματος", "parent": "🤝 Ραντεβού με γονέα"}
EARLY = timedelta(minutes=15)          # άνοιγμα αίθουσας πριν από την ώρα
LATE = timedelta(minutes=60)           # ... και μετά το τέλος


def db():
    return get_db()


def parse(dt):
    try:
        return datetime.strptime(dt[:16], "%Y-%m-%dT%H:%M")
    except (ValueError, TypeError):
        return None


def now():
    return datetime.now().replace(second=0, microsecond=0)


# ------------------------------------------------------------------ Jitsi
def config(s=None):
    s = s or get_settings()
    mode = s.get("jitsi_mode") or "public"
    if mode == "jaas" and s.get("jitsi_app_id") and s.get("jaas_kid") and s.get("jaas_private_key"):
        return {"mode": "jaas", "domain": "8x8.vc", "script": f"https://8x8.vc/{s['jitsi_app_id']}/external_api.js",
                "prefix": f"{s['jitsi_app_id']}/", "embed": True}
    if mode == "self" and s.get("jitsi_domain"):
        d = s["jitsi_domain"].replace("https://", "").replace("http://", "").strip("/")
        return {"mode": "self", "domain": d, "script": f"https://{d}/external_api.js", "prefix": "", "embed": True}
    return {"mode": "public", "domain": "meet.jit.si", "script": None, "prefix": "", "embed": False}


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def jwt_token(user, room, moderator, s=None):
    """JWT για JaaS (RS256) ή για δικό σου server με token auth (HS256). None όταν δεν χρειάζεται."""
    s = s or get_settings()
    cfg = config(s)
    t = int(time.time())
    user_ctx = {"id": str(user["id"]), "name": user["full_name"], "email": "", "avatar": ""}
    if cfg["mode"] == "jaas":
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        header = {"alg": "RS256", "typ": "JWT", "kid": s["jaas_kid"].strip()}
        payload = {"aud": "jitsi", "iss": "chat", "sub": s["jitsi_app_id"].strip(), "room": "*",
                   "iat": t, "nbf": t - 10, "exp": t + 4 * 3600,
                   "context": {"user": {**user_ctx, "moderator": "true" if moderator else "false"},
                               "features": {"livestreaming": "false", "recording": "false",
                                            "transcription": "false", "outbound-call": "false"}}}
        signing = f"{_b64(json.dumps(header).encode())}.{_b64(json.dumps(payload, ensure_ascii=False).encode())}"
        key = serialization.load_pem_private_key(s["jaas_private_key"].strip().encode(), None)
        sig = key.sign(signing.encode(), padding.PKCS1v15(), hashes.SHA256())
        return f"{signing}.{_b64(sig)}"
    if cfg["mode"] == "self" and s.get("jitsi_app_id") and s.get("jitsi_secret"):
        header = {"alg": "HS256", "typ": "JWT"}
        payload = {"aud": "jitsi", "iss": s["jitsi_app_id"].strip(), "sub": "*", "room": room,
                   "iat": t, "nbf": t - 10, "exp": t + 4 * 3600,
                   "context": {"user": {**user_ctx, "moderator": bool(moderator),
                                        "affiliation": "owner" if moderator else "member"}}}
        signing = f"{_b64(json.dumps(header).encode())}.{_b64(json.dumps(payload, ensure_ascii=False).encode())}"
        sig = hmac.new(s["jitsi_secret"].strip().encode(), signing.encode(), hashlib.sha256).digest()
        return f"{signing}.{_b64(sig)}"
    return None


def new_room():
    return "ylimou-" + secrets.token_urlsafe(12).replace("_", "x").replace("-", "y")


# ------------------------------------------------------------------ δικαιώματα
def can_join(m, user=None):
    """(μπορεί, συντονιστής)"""
    from school import my_children
    u = user or g.user
    teacher_id = db().execute("SELECT teacher_id FROM classes WHERE id=?", (m["class_id"],)).fetchone()
    teacher_id = teacher_id["teacher_id"] if teacher_id else None
    if u["role"] == "teacher" and (u["is_admin"] or u["id"] in (teacher_id, m["created_by"])):
        return True, True
    if m["kind"] == "lesson" and u["role"] == "student":
        ok = db().execute("SELECT 1 FROM enrollments WHERE class_id=? AND student_id=?",
                          (m["class_id"], u["id"])).fetchone()
        return bool(ok), False
    if u["role"] == "parent":
        kids = {k["id"] for k in my_children()}
        if m["kind"] == "parent":
            return m["parent_id"] == u["id"], False
        if m["kind"] == "parents":
            ok = db().execute(f"""SELECT 1 FROM enrollments WHERE class_id=? AND student_id IN
                                  ({','.join('?' * len(kids)) or 'NULL'})""", (m["class_id"], *kids)).fetchone()
            return bool(ok), False
    return False, False


def window(m):
    st = parse(m["starts"])
    return st - EARLY, st + timedelta(minutes=m["duration"] or 60) + LATE


def is_open(m):
    a, b = window(m)
    return a <= datetime.now() <= b and not m["ended_at"]


def upcoming_for(user, days=7, limit=6):
    """Βιντεοκλήσεις του χρήστη από τώρα και για τις επόμενες μέρες."""
    from school import my_children, student_classes
    start = (datetime.now() - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M")
    end = (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M")
    base = """SELECT m.*, c.name AS class_name, s.name AS subject_name, pu.full_name AS parent_name,
              su.full_name AS student_name, tu.full_name AS teacher_name FROM meetings m
              LEFT JOIN classes c ON c.id=m.class_id LEFT JOIN subjects s ON s.id=c.subject_id
              LEFT JOIN users pu ON pu.id=m.parent_id LEFT JOIN users su ON su.id=m.student_id
              LEFT JOIN users tu ON tu.id=c.teacher_id
              WHERE m.starts BETWEEN ? AND ? AND m.ended_at IS NULL"""
    if user["role"] == "student":
        ids = [c["id"] for c in student_classes(user["id"])] or [0]
        rows = db().execute(base + f" AND m.kind='lesson' AND m.class_id IN ({','.join('?' * len(ids))})"
                            " ORDER BY m.starts", (start, end, *ids)).fetchall()
    elif user["role"] == "parent":
        ids = sorted({c["id"] for k in my_children() for c in student_classes(k["id"])}) or [0]
        rows = db().execute(base + f""" AND ((m.kind='parents' AND m.class_id IN ({','.join('?' * len(ids))}))
                                OR (m.kind='parent' AND m.parent_id=?)) ORDER BY m.starts""",
                            (start, end, *ids, user["id"])).fetchall()
    else:
        rows = db().execute(base + " AND (c.teacher_id=? OR m.created_by=?) ORDER BY m.starts",
                            (start, end, user["id"], user["id"])).fetchall()
    return [r for r in rows if window(r)[1] >= datetime.now()][:limit]


def participants(m):
    """Όσοι πρέπει να ειδοποιηθούν: [(user_id, ρόλος, μαθητής για τον οποίο)]"""
    from school import class_students, parents_of
    if m["kind"] == "lesson":
        return [(s["id"], "student", s) for s in class_students(m["class_id"])]
    if m["kind"] == "parents":
        out = []
        for s in class_students(m["class_id"]):
            out += [(p["id"], "parent", s) for p in parents_of(s["id"])]
        return list({x[0]: x for x in out}.values())
    st = db().execute("SELECT * FROM users WHERE id=?", (m["student_id"],)).fetchone()
    return [(m["parent_id"], "parent", st)]


def announce(m, title, body, email):
    from school import notify
    for uid, role, _s in participants(m):
        notify(uid, title, body, url_for("meet.room", mid=m["id"]), email=email and role == "parent")


def contacts():
    """(parent_id, student_id, ετικέτα, class_id) για τα ατομικά ραντεβού."""
    q = """SELECT DISTINCT pu.id AS pid, pu.full_name AS pname, st.id AS sid, st.full_name AS sname, c.id AS cid
           FROM classes c JOIN enrollments e ON e.class_id=c.id JOIN users st ON st.id=e.student_id
           JOIN parent_links pl ON pl.student_id=st.id JOIN users pu ON pu.id=pl.parent_id
           WHERE (c.teacher_id=? OR ?) AND st.active=1 ORDER BY st.full_name"""
    seen, out = set(), []
    for r in db().execute(q, (g.user["id"], 1 if g.user["is_admin"] else 0)):
        if (r["pid"], r["sid"]) not in seen:
            seen.add((r["pid"], r["sid"]))
            out.append((r["pid"], r["sid"], f"{r['pname']} (γονέας: {r['sname']})", r["cid"]))
    return out


# ================================================================== καθηγητής
@bp.route("/synantiseis", methods=["GET", "POST"])
def index():
    u = g.user
    if request.method == "POST":
        from school import own_class
        kind = request.form.get("kind")
        day, tm = request.form.get("date"), request.form.get("time")
        starts = f"{day}T{tm}" if day and tm else None
        if kind not in KINDS or not parse(starts or ""):
            flash("Διάλεξε είδος, ημερομηνία και ώρα.", "error")
            return redirect(url_for("meet.index"))
        parent_id = student_id = None
        if kind == "parent":
            key = request.form.get("who", "")
            match = next((c for c in contacts() if f"{c[0]}:{c[1]}" == key), None)
            if not match:
                flash("Διάλεξε γονέα.", "error")
                return redirect(url_for("meet.index"))
            parent_id, student_id, _, cid = match
        else:
            cid = request.form.get("class_id", type=int)
        c = own_class(cid)
        title = request.form.get("title", "").strip() or {
            "lesson": f"Online μάθημα {c['subject_name']}", "parents": f"Ενημέρωση γονέων – {c['subject_name']}",
            "parent": f"Συνάντηση για {db().execute('SELECT full_name FROM users WHERE id=?', (student_id or 0,)).fetchone()[0] if student_id else ''}"}[kind]
        mid = db().execute("""INSERT INTO meetings(kind, class_id, parent_id, student_id, title, room, starts, duration,
                              notes, created_by) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                           (kind, cid, parent_id, student_id, title, new_room(), starts,
                            request.form.get("duration", type=int) or 60, request.form.get("notes", "").strip(),
                            u["id"])).lastrowid
        m = db().execute("SELECT * FROM meetings WHERE id=?", (mid,)).fetchone()
        if request.form.get("notify"):
            st = parse(starts)
            announce(m, f"{KINDS[kind].split(' ', 1)[0]} {title}",
                     f"{st:%d/%m/%Y} στις {st:%H:%M} · {c['subject_name']}. Ο σύνδεσμος ενεργοποιείται 15' πριν.",
                     email=True)
        db().commit()
        flash("Η βιντεοκλήση προγραμματίστηκε" + (" και στάλθηκαν ειδοποιήσεις." if request.form.get("notify") else "."),
              "ok")
        return redirect(url_for("meet.index"))
    upcoming = upcoming_for(u, days=60, limit=50)
    past = db().execute("""SELECT m.*, c.name AS class_name, s.name AS subject_name, pu.full_name AS parent_name,
                           (SELECT COUNT(DISTINCT user_id) FROM meeting_joins j WHERE j.meeting_id=m.id) AS n_joined
                           FROM meetings m LEFT JOIN classes c ON c.id=m.class_id LEFT JOIN subjects s ON s.id=c.subject_id
                           LEFT JOIN users pu ON pu.id=m.parent_id
                           WHERE (c.teacher_id=? OR m.created_by=?) AND (m.ended_at IS NOT NULL OR m.starts < ?)
                           ORDER BY m.starts DESC LIMIT 30""",
                        (u["id"], u["id"], (datetime.now() - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M"))).fetchall()
    classes = db().execute("""SELECT c.id, c.name, s.name AS subject_name FROM classes c JOIN subjects s ON
                              s.id=c.subject_id WHERE c.teacher_id=? OR ? ORDER BY s.name""",
                           (u["id"], 1 if u["is_admin"] else 0)).fetchall()
    return render_template("meet/index.html", upcoming=upcoming, past=past, classes=classes, contacts=contacts(),
                           KINDS=KINDS, cfg=config(), today=date.today().isoformat(), is_open=is_open,
                           pre_class=request.args.get("cid", type=int), pre_kind=request.args.get("kind"))


@bp.post("/tmima/<int:cid>/live")
def class_live(cid):
    """Άμεσο online μάθημα: δημιουργία αίθουσας τώρα και ειδοποίηση των μαθητών."""
    from school import own_class
    c = own_class(cid)
    mid = db().execute("""INSERT INTO meetings(kind, class_id, title, room, starts, duration, created_by, started_at)
                          VALUES ('lesson',?,?,?,?,?,?,?)""",
                       (cid, f"Online μάθημα {c['subject_name']}", new_room(), now().strftime("%Y-%m-%dT%H:%M"),
                        request.form.get("duration", type=int) or 90, g.user["id"],
                        datetime.now().isoformat(timespec="seconds"))).lastrowid
    m = db().execute("SELECT * FROM meetings WHERE id=?", (mid,)).fetchone()
    announce(m, f"🔴 Το online μάθημα ξεκίνησε: {c['subject_name']}", "Πάτα για να μπεις στην τάξη.", email=False)
    db().commit()
    return redirect(url_for("meet.room", mid=mid))


def _mine(mid):
    from school import own_class
    m = db().execute("SELECT * FROM meetings WHERE id=?", (mid,)).fetchone()
    if not m:
        abort(404)
    own_class(m["class_id"])
    return m


@bp.post("/synantiseis/<int:mid>/end")
def end(mid):
    m = _mine(mid)
    db().execute("UPDATE meetings SET ended_at=? WHERE id=?", (datetime.now().isoformat(timespec="seconds"), mid))
    db().execute("UPDATE meeting_joins SET left_at=? WHERE meeting_id=? AND left_at IS NULL",
                 (datetime.now().isoformat(timespec="seconds"), mid))
    db().commit()
    flash("Η βιντεοκλήση έκλεισε.", "ok")
    if m["kind"] == "lesson" and not m["lesson_id"]:
        return redirect(url_for("meet.attendance", mid=mid))
    return redirect(url_for("meet.index"))


@bp.post("/synantiseis/<int:mid>/delete")
def delete(mid):
    m = _mine(mid)
    if not m["started_at"] and parse(m["starts"]) > datetime.now():
        st = parse(m["starts"])
        announce(m, f"Ακύρωση: {m['title']}", f"Η βιντεοκλήση της {st:%d/%m} στις {st:%H:%M} ακυρώθηκε.",
                 email=m["kind"] != "lesson")
    db().execute("DELETE FROM meetings WHERE id=?", (mid,))
    db().commit()
    flash("Η βιντεοκλήση διαγράφηκε.", "ok")
    return redirect(url_for("meet.index"))


def joined_minutes(mid):
    """{user_id: λεπτά παρουσίας} από τα γεγονότα σύνδεσης/αποσύνδεσης."""
    out = {}
    for r in db().execute("SELECT * FROM meeting_joins WHERE meeting_id=?", (mid,)):
        a = datetime.fromisoformat(r["joined"])
        b = datetime.fromisoformat(r["left_at"]) if r["left_at"] else datetime.now()
        out[r["user_id"]] = out.get(r["user_id"], 0) + max(1, int((b - a).total_seconds() // 60))
    return out


@bp.route("/synantiseis/<int:mid>/attendance")
def attendance(mid):
    """Από το online μάθημα στο παρουσιολόγιο: δημιουργεί το μάθημα και προτείνει παρουσίες."""
    m = _mine(mid)
    if m["kind"] != "lesson":
        abort(404)
    if not m["lesson_id"]:
        lid = db().execute("INSERT INTO lessons(class_id, date, hours, topic) VALUES (?,?,?,?)",
                           (m["class_id"], m["starts"][:10], round((m["duration"] or 60) / 60 * 2) / 2 or 1,
                            f"🎥 {m['title']}")).lastrowid
        db().execute("UPDATE meetings SET lesson_id=? WHERE id=?", (lid, mid))
        db().commit()
        m = db().execute("SELECT * FROM meetings WHERE id=?", (mid,)).fetchone()
    flash("Οι παρουσίες συμπληρώθηκαν από όσους μπήκαν στο online μάθημα. Έλεγξε και πάτα Αποθήκευση.", "ok")
    return redirect(url_for("school.lesson", cid=m["class_id"], lid=m["lesson_id"], meeting=mid))


def suggested_status(mid, students):
    mins = joined_minutes(mid)
    m = db().execute("SELECT * FROM meetings WHERE id=?", (mid,)).fetchone()
    first = {r["user_id"]: r["j"] for r in db().execute(
        "SELECT user_id, MIN(joined) j FROM meeting_joins WHERE meeting_id=? GROUP BY user_id", (mid,))}
    start = datetime.fromisoformat(m["started_at"]) if m and m["started_at"] else None
    out = {}
    for s in students:
        if s["id"] not in mins:
            out[s["id"]] = ("απών", "δεν συνδέθηκε")
        elif start and datetime.fromisoformat(first[s["id"]]) > start + timedelta(minutes=10):
            out[s["id"]] = ("καθυστέρηση", f"online {mins[s['id']]}'")
        else:
            out[s["id"]] = ("παρών", f"online {mins[s['id']]}'")
    return out


# ================================================================== όλοι
@bp.route("/meet/<int:mid>")
def room(mid):
    m = db().execute("""SELECT m.*, c.name AS class_name, s.name AS subject_name FROM meetings m
                        LEFT JOIN classes c ON c.id=m.class_id LEFT JOIN subjects s ON s.id=c.subject_id
                        WHERE m.id=?""", (mid,)).fetchone()
    if not m:
        abort(404)
    ok, mod = can_join(m)
    if not ok:
        abort(403)
    a, b = window(m)
    state = "ended" if m["ended_at"] else ("early" if datetime.now() < a and not mod else
                                           "late" if datetime.now() > b and not mod else "open")
    if mod and state == "open" and not m["started_at"]:
        db().execute("UPDATE meetings SET started_at=? WHERE id=?", (datetime.now().isoformat(timespec="seconds"), mid))
        if m["kind"] == "lesson":
            announce(m, f"🔴 Το online μάθημα ξεκίνησε: {m['subject_name']}", "Πάτα για να μπεις στην τάξη.",
                     email=False)
        db().commit()
    cfg = config()
    room_name = cfg["prefix"] + m["room"]
    token = jwt_token(g.user, m["room"], mod) if state == "open" else None
    people = []
    if mod:
        mins = joined_minutes(mid)
        people = [(db().execute("SELECT full_name FROM users WHERE id=?", (uid,)).fetchone()[0], n)
                  for uid, n in mins.items() if uid != g.user["id"]]
    resp = make_response(render_template(
        "meet/room.html", m=m, mod=mod, state=state, cfg=cfg, room_name=room_name, token=token, KINDS=KINDS,
        opens=a, people=people, public_url=f"https://meet.jit.si/{m['room']}"))
    # κάμερα/μικρόφωνο/κοινή χρήση οθόνης μόνο για τη σελίδα της κλήσης και το iframe του Jitsi
    allow = f'"https://{cfg["domain"]}"'
    resp.headers["Permissions-Policy"] = (f"geolocation=(), camera=(self {allow}), microphone=(self {allow}), "
                                          f"display-capture=(self {allow}), fullscreen=(self {allow})")
    return resp


@bp.post("/meet/<int:mid>/event")
def event(mid):
    """Καταγραφή εισόδου/εξόδου (για τις παρουσίες του online μαθήματος)."""
    m = db().execute("SELECT * FROM meetings WHERE id=?", (mid,)).fetchone()
    if not m or not can_join(m)[0]:
        abort(403)
    ev = (request.get_json(silent=True) or {}).get("ev") or request.form.get("ev")
    ts = datetime.now().isoformat(timespec="seconds")
    open_row = db().execute("SELECT id FROM meeting_joins WHERE meeting_id=? AND user_id=? AND left_at IS NULL",
                            (mid, g.user["id"])).fetchone()
    if ev == "joined" and not open_row:
        db().execute("INSERT INTO meeting_joins(meeting_id, user_id, joined) VALUES (?,?,?)", (mid, g.user["id"], ts))
    elif ev == "left" and open_row:
        db().execute("UPDATE meeting_joins SET left_at=? WHERE id=?", (ts, open_row["id"]))
    db().commit()
    return jsonify({"ok": True})


@bp.route("/my/meetings")
def my():
    return render_template("meet/my.html", items=upcoming_for(g.user, days=30, limit=30), KINDS=KINDS,
                           is_open=is_open)


def init_app(app):
    app.register_blueprint(bp)
    app.jinja_env.globals["meet_upcoming"] = upcoming_for
    app.jinja_env.globals["meet_is_open"] = is_open
    app.jinja_env.globals["MEET_KINDS"] = KINDS

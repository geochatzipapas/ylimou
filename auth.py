"""Λογαριασμοί, σύνδεση και δικαιώματα ανά ρόλο (καθηγητής / μαθητής / γονέας)."""
import secrets
import time
import unicodedata
from datetime import timedelta
from functools import wraps

from flask import (Blueprint, abort, flash, g, redirect, render_template, request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from db import get_db

bp = Blueprint("auth", __name__)

ROLE_LABELS = {"teacher": "Καθηγητής", "student": "Μαθητής", "parent": "Γονέας"}

# --------------------------------------------------------------- δικαιώματα
PUBLIC = {"auth.login", "auth.setup", "auth.register", "static", "health", "push.service_worker", "cal.ics", "gdpr.privacy"}
COMMON = {"auth.logout", "auth.account", "index", "school.notifications", "school.notification_open",
          "school.join", "school.join_form", "comms.week", "comms.threads", "comms.thread_new",
          "comms.thread", "push.key", "push.subscribe", "push.unsubscribe", "push.test", "cal.calendar",
          "cal.events", "cal.ics_link", "gdpr.consent", "meet.room", "meet.event",
          "meet.my"}
STUDENT_EXTRA = {"glossa_editor", "glossa_run", "glossa_check", "glossa_format", "glossa_wrap",
                 "glossa_save", "glossa_delete"}
ADMIN_ONLY = {"settings_page", "settings_models", "auth.users", "auth.user_toggle", "auth.user_reset",
              "backups_page", "backup_now", "backup_full", "backup_file"}


def allowed(user, endpoint):
    """Κανόνας ονομάτων: σελίδες μαθητή = «…student_*», γονέα = «…parent_*», όλες οι άλλες = καθηγητή."""
    if endpoint in PUBLIC:
        return True
    if user is None:
        return False
    if endpoint in COMMON:
        return True
    name = endpoint.rsplit(".", 1)[-1]
    if user["role"] == "student":
        return name.startswith("student_") or endpoint in STUDENT_EXTRA
    if user["role"] == "parent":
        return name.startswith("parent_")
    if name.startswith(("student_", "parent_")):
        return False
    if endpoint in ADMIN_ONLY or endpoint.startswith(("fin.", "gdpr.", "imp.", "sys.", "rep.")):   # μόνο ο διαχειριστής
        return bool(user["is_admin"])
    return True


def load_user():
    g.user = None
    uid = session.get("uid")
    if uid:
        u = get_db().execute("SELECT * FROM users WHERE id=? AND active=1", (uid,)).fetchone()
        if u is None:
            session.clear()
        g.user = u


def guard():
    """before_request: σύνδεση, πρώτη ρύθμιση και έλεγχος δικαιωμάτων."""
    load_user()
    ep = request.endpoint or ""
    if ep == "static":
        return None
    if not get_db().execute("SELECT 1 FROM users LIMIT 1").fetchone():
        return None if ep == "auth.setup" else redirect(url_for("auth.setup"))
    if g.user is None:
        if ep in PUBLIC:
            return None
        return redirect(url_for("auth.login", next=request.full_path.rstrip("?") if request.method == "GET" else None))
    if g.user["must_change"] and ep not in ("auth.account", "auth.logout", "static"):
        flash("Για λόγους ασφαλείας, άλλαξε τον προσωρινό κωδικό σου.", "error")
        return redirect(url_for("auth.account"))
    if not allowed(g.user, ep):
        abort(403)
    return None


def role_required(*roles):
    def deco(f):
        @wraps(f)
        def inner(*a, **kw):
            if g.user is None or g.user["role"] not in roles:
                abort(403)
            return f(*a, **kw)
        return inner
    return deco


# --------------------------------------------------------------- βοηθητικά
def new_password(n=8):
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(n))


TRANSLIT = {"α": "a", "β": "v", "γ": "g", "δ": "d", "ε": "e", "ζ": "z", "η": "i", "θ": "th", "ι": "i", "κ": "k",
            "λ": "l", "μ": "m", "ν": "n", "ξ": "x", "ο": "o", "π": "p", "ρ": "r", "σ": "s", "ς": "s", "τ": "t",
            "υ": "y", "φ": "f", "χ": "ch", "ψ": "ps", "ω": "o"}


def translit(text):
    t = unicodedata.normalize("NFD", text.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = t.replace("ου", "ou").replace("αι", "ai").replace("ει", "ei").replace("οι", "oi")
    return "".join(TRANSLIT.get(c, c if c.isascii() and c.isalnum() else "") for c in t)


def make_username(full_name, prefix=""):
    parts = [translit(p) for p in full_name.split() if translit(p)]
    base = (parts[0][0] + "." + parts[-1]) if len(parts) >= 2 else (parts[0] if parts else "user")
    base = (prefix + base)[:24]
    db = get_db()
    name, k = base, 1
    while db.execute("SELECT 1 FROM users WHERE username=?", (name,)).fetchone():
        k += 1
        name = f"{base}{k}"
    return name


def create_user(role, full_name, username=None, password=None, email="", phone="", is_admin=0, must_change=1):
    db = get_db()
    username = (username or "").strip() or make_username(full_name, "g." if role == "parent" else "")
    if db.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
        raise ValueError(f"Το όνομα χρήστη «{username}» υπάρχει ήδη.")
    password = password or new_password()
    uid = db.execute("""INSERT INTO users(username, password_hash, role, full_name, email, phone, is_admin, must_change)
                        VALUES (?,?,?,?,?,?,?,?)""",
                     (username, generate_password_hash(password), role, full_name.strip(), email.strip(),
                      phone.strip(), is_admin, must_change)).lastrowid
    return uid, username, password


# --------------------------------------------------------------- σελίδες
@bp.route("/setup", methods=["GET", "POST"])
def setup():
    db = get_db()
    if db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
        return redirect(url_for("auth.login"))
    if request.method == "POST":
        name = request.form.get("full_name", "").strip()
        user = request.form.get("username", "").strip()
        pw = request.form.get("password", "")
        if not name or not user or len(pw) < 6:
            flash("Συμπλήρωσε όνομα, όνομα χρήστη και κωδικό τουλάχιστον 6 χαρακτήρων.", "error")
        elif pw != request.form.get("password2"):
            flash("Οι κωδικοί δεν ταιριάζουν.", "error")
        else:
            uid, _, _ = create_user("teacher", name, user, pw, request.form.get("email", ""), is_admin=1, must_change=0)
            # τα υπάρχοντα τμήματα και έγγραφα ανήκουν στον πρώτο καθηγητή
            db.execute("UPDATE classes SET teacher_id=? WHERE teacher_id IS NULL", (uid,))
            db.execute("UPDATE documents SET created_by=? WHERE created_by IS NULL", (uid,))
            db.execute("UPDATE glossa_programs SET user_id=? WHERE user_id IS NULL", (uid,))
            db.commit()
            session.clear()
            session.permanent = True
            session["uid"] = uid
            flash("Ο λογαριασμός διαχειριστή δημιουργήθηκε. Καλώς ήρθες!", "ok")
            return redirect(url_for("index"))
    return render_template("auth/setup.html")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        import security
        db = get_db()
        uname = request.form.get("username", "").strip().lower()
        ip_key, user_key = f"login-ip:{security.client_ip()}", f"login-user:{uname}"
        if security.too_many(ip_key, 20, 900) or security.too_many(user_key, 8, 900):
            flash("Πολλές αποτυχημένες προσπάθειες. Δοκίμασε ξανά σε 15 λεπτά.", "error")
            return render_template("auth/login.html"), 429
        u = db.execute("SELECT * FROM users WHERE username=?", (uname,)).fetchone()
        ok = u and u["active"] and check_password_hash(u["password_hash"], request.form.get("password", ""))
        if not ok:
            security.hit(ip_key)
            security.hit(user_key)
        else:
            security.clear(user_key)
        if ok:
            session.clear()
            session.permanent = bool(request.form.get("remember"))
            session["uid"] = u["id"]
            db.execute("UPDATE users SET last_login=CURRENT_TIMESTAMP WHERE id=?", (u["id"],))
            db.commit()
            nxt = request.args.get("next") or ""
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("index"))
        time.sleep(0.8)
        flash("Λάθος όνομα χρήστη ή κωδικός.", "error")
    return render_template("auth/login.html")


@bp.route("/register", methods=["GET", "POST"])
def register():
    """Δημιουργία λογαριασμού μαθητή από τον ίδιο (π.χ. μετά από σάρωση QR τμήματος)."""
    from db import get_settings
    nxt = request.args.get("next") or ""
    safe_next = nxt if nxt.startswith("/") and not nxt.startswith("//") else ""
    if get_settings().get("allow_signup") != "1":
        flash("Η δημιουργία λογαριασμού γίνεται μόνο από τον καθηγητή.", "error")
        return redirect(url_for("auth.login", next=safe_next or None))
    if request.method == "POST":
        import security
        name = request.form.get("full_name", "").strip()
        user = request.form.get("username", "").strip()
        pw = request.form.get("password", "")
        rkey = f"register:{security.client_ip()}"
        if security.too_many(rkey, 10, 3600):
            flash("Πολλές εγγραφές από αυτή τη σύνδεση. Δοκίμασε αργότερα.", "error")
        elif len(name.split()) < 2:
            flash("Γράψε ονοματεπώνυμο (όνομα και επώνυμο).", "error")
        elif not user or not all(c.isalnum() or c in "._-" for c in user):
            flash("Το όνομα χρήστη μπορεί να έχει γράμματα, αριθμούς και . _ -", "error")
        elif len(pw) < 6 or pw != request.form.get("password2"):
            flash("Ο κωδικός πρέπει να έχει τουλάχιστον 6 χαρακτήρες και να ταιριάζει.", "error")
        else:
            try:
                uid, _, _ = create_user("student", name, user, pw, request.form.get("email", ""), must_change=0)
                security.hit(rkey)
                get_db().commit()
                session.clear()
                session.permanent = True
                session["uid"] = uid
                flash("Ο λογαριασμός σου δημιουργήθηκε!", "ok")
                return redirect(safe_next or url_for("index"))
            except ValueError as e:
                flash(str(e), "error")
    return render_template("auth/register.html", next=safe_next)


@bp.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@bp.route("/account", methods=["GET", "POST"])
def account():
    db = get_db()
    if request.method == "POST":
        u = g.user
        if request.form.get("form") == "profile":
            db.execute("UPDATE users SET full_name=?, email=?, phone=? WHERE id=?",
                       (request.form.get("full_name", u["full_name"]).strip() or u["full_name"],
                        request.form.get("email", "").strip(), request.form.get("phone", "").strip(), u["id"]))
            db.commit()
            flash("Τα στοιχεία αποθηκεύτηκαν.", "ok")
        else:
            cur, new, new2 = (request.form.get(k, "") for k in ("current", "new", "new2"))
            if not check_password_hash(u["password_hash"], cur):
                flash("Ο τρέχων κωδικός δεν είναι σωστός.", "error")
            elif len(new) < 6 or new != new2:
                flash("Ο νέος κωδικός πρέπει να έχει τουλάχιστον 6 χαρακτήρες και να ταιριάζει.", "error")
            else:
                db.execute("UPDATE users SET password_hash=?, must_change=0 WHERE id=?",
                           (generate_password_hash(new), u["id"]))
                db.commit()
                flash("Ο κωδικός άλλαξε.", "ok")
                return redirect(url_for("index"))
        return redirect(url_for("auth.account"))
    return render_template("auth/account.html")


@bp.route("/users", methods=["GET", "POST"])
def users():
    """Διαχειριστής: λογαριασμοί καθηγητών."""
    db = get_db()
    created = None
    if request.method == "POST":
        try:
            uid, username, pw = create_user("teacher", request.form.get("full_name", ""),
                                            request.form.get("username"), email=request.form.get("email", ""),
                                            is_admin=1 if request.form.get("is_admin") else 0)
            db.commit()
            created = {"name": request.form.get("full_name"), "username": username, "password": pw}
        except ValueError as e:
            flash(str(e), "error")
    teachers = db.execute("""SELECT u.*, (SELECT COUNT(*) FROM classes WHERE teacher_id=u.id) AS n_classes
                             FROM users u WHERE role='teacher' ORDER BY full_name""").fetchall()
    counts = {r["role"]: r["n"] for r in db.execute("SELECT role, COUNT(*) AS n FROM users GROUP BY role")}
    return render_template("auth/users.html", teachers=teachers, created=created, counts=counts)


@bp.post("/users/<int:uid>/toggle")
def user_toggle(uid):
    db = get_db()
    if uid == g.user["id"]:
        flash("Δεν μπορείς να απενεργοποιήσεις τον εαυτό σου.", "error")
    else:
        db.execute("UPDATE users SET active = 1 - active WHERE id=? AND role='teacher'", (uid,))
        db.commit()
    return redirect(url_for("auth.users"))


@bp.post("/users/<int:uid>/reset")
def user_reset(uid):
    db = get_db()
    pw = new_password()
    db.execute("UPDATE users SET password_hash=?, must_change=1 WHERE id=? AND role='teacher'",
               (generate_password_hash(pw), uid))
    import privacy
    privacy.log("επαναφορά κωδικού", "user", uid, "")
    db.commit()
    u = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    flash(f"Νέος προσωρινός κωδικός για {u['full_name']} ({u['username']}): {pw}", "ok")
    return redirect(url_for("auth.users"))


def init_app(app):
    app.register_blueprint(bp)
    app.before_request(guard)
    app.permanent_session_lifetime = timedelta(days=30)
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")

    @app.context_processor
    def inject_user():
        u = getattr(g, "user", None)
        unread = 0
        if u is not None:
            unread = get_db().execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND read=0",
                                      (u["id"],)).fetchone()[0]
        return {"current_user": u, "ROLE_LABELS": ROLE_LABELS, "unread": unread}

    @app.errorhandler(403)
    def forbidden(_e):
        return render_template("auth/forbidden.html"), 403

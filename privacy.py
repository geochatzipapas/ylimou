"""Προσωπικά δεδομένα (GDPR): πολιτική απορρήτου, συγκατάθεση, εξαγωγή, διαγραφή/ανωνυμοποίηση, καταγραφή αλλαγών."""
import io
import json
import os
import secrets
import zipfile
from datetime import datetime

from flask import (Blueprint, abort, flash, g, redirect, render_template, request, send_file, session, url_for)
from werkzeug.security import generate_password_hash

import render
from db import get_db, get_settings

bp = Blueprint("gdpr", __name__)

DEFAULT_POLICY = """## Ποιος είναι ο υπεύθυνος επεξεργασίας

**{school}**{address}{contact}

## Ποια δεδομένα κρατάμε

- **Στοιχεία λογαριασμού:** ονοματεπώνυμο, όνομα χρήστη, email και τηλέφωνο (αν δοθούν).
- **Στοιχεία φοίτησης:** τμήματα, παρουσίες/απουσίες, βαθμοί, αξιολογήσεις, εργασίες, απαντήσεις σε τεστ, αναφορές προόδου.
- **Οικονομικά στοιχεία:** χρεώσεις διδάκτρων και πληρωμές (όχι στοιχεία καρτών ή τραπεζικών λογαριασμών).
- **Επικοινωνία:** μηνύματα μεταξύ γονέων και καθηγητών, ειδοποιήσεις.
- **Τεχνικά στοιχεία:** ημερομηνία τελευταίας σύνδεσης, συνδρομή ειδοποιήσεων στη συσκευή (αν την ενεργοποιήσεις).

Δεν συλλέγουμε δεδομένα υγείας ή άλλα ειδικές κατηγορίες δεδομένων.

## Για ποιον σκοπό

Για την οργάνωση της διδασκαλίας, την ενημέρωση γονέων για την πρόοδο και τις παρουσίες, την επικοινωνία και τη
διαχείριση των διδάκτρων. Τα δεδομένα **δεν** χρησιμοποιούνται για διαφήμιση και **δεν** πωλούνται.

## Νομική βάση

Η εκτέλεση της συμφωνίας φοίτησης (άρθρο 6 παρ. 1 β΄ ΓΚΠΔ), η συμμόρφωση με φορολογικές υποχρεώσεις για τα
οικονομικά (άρθρο 6 παρ. 1 γ΄) και, για τη χρήση της ηλεκτρονικής πλατφόρμας από ανήλικους μαθητές, η συγκατάθεση
του γονέα/κηδεμόνα (άρθρο 6 παρ. 1 α΄ και άρθρο 8).

## Ποιος τα βλέπει

- Ο **μαθητής** βλέπει μόνο τα δικά του στοιχεία.
- Ο **γονέας/κηδεμόνας** βλέπει μόνο τα στοιχεία των δικών του παιδιών.
- Ο **καθηγητής** βλέπει τους μαθητές των τμημάτων του. Τα οικονομικά τα βλέπει μόνο η διεύθυνση.
- **Τεχνητή νοημοσύνη:** όταν ο καθηγητής ζητά βοήθεια από AI (π.χ. πρόταση βαθμού σε απάντηση ανάπτυξης), στέλνεται
  στον πάροχο AI μόνο το κείμενο της ερώτησης και της απάντησης, **χωρίς όνομα** ή άλλα στοιχεία του μαθητή.

## Βιντεοκλήσεις

Τα online μαθήματα και οι συναντήσεις γίνονται μέσω **Jitsi Meet** {jitsi}. Δεν καταγράφονται (ούτε εικόνα ούτε
ήχος). Στον πάροχο της κλήσης φτάνει μόνο το όνομα που εμφανίζεται στην κλήση. Η εφαρμογή κρατά μόνο πότε μπήκε
και βγήκε κάθε συμμετέχων, για τις παρουσίες του μαθήματος. Η κάμερα και το μικρόφωνο ενεργοποιούνται μόνο με την
άδειά σου και μπορείς να τα κλείσεις οποιαδήποτε στιγμή.

## Για πόσο

Όσο διαρκεί η φοίτηση και έως {retention} μετά τη λήξη της. Τα οικονομικά στοιχεία κρατούνται όσο ορίζει η
φορολογική νομοθεσία. Μετά τα δεδομένα διαγράφονται ή ανωνυμοποιούνται.

## Τα δικαιώματά σου

Έχεις δικαίωμα **πρόσβασης**, **διόρθωσης**, **διαγραφής**, **περιορισμού**, **φορητότητας** και **εναντίωσης**, καθώς
και να **ανακαλέσεις τη συγκατάθεση** οποιαδήποτε στιγμή. Ο γονέας μπορεί να κατεβάσει όλα τα δεδομένα του παιδιού
του από τη σελίδα του παιδιού («Λήψη δεδομένων»). Για οτιδήποτε άλλο επικοινώνησε μαζί μας. Έχεις επίσης δικαίωμα
καταγγελίας στην **Αρχή Προστασίας Δεδομένων Προσωπικού Χαρακτήρα** (www.dpa.gr).

## Ασφάλεια

Πρόσβαση μόνο με προσωπικό κωδικό, κρυπτογραφημένη σύνδεση (https) όπου η εφαρμογή είναι online, καταγραφή κάθε
αλλαγής βαθμών, παρουσιών και πληρωμών, και τακτικά αντίγραφα ασφαλείας.
"""


def db():
    return get_db()


# ------------------------------------------------------------------ καταγραφή αλλαγών
def log(action, entity="", entity_id=None, details=""):
    u = getattr(g, "user", None)
    db().execute("""INSERT INTO audit(ts, user_id, user_name, action, entity, entity_id, details)
                    VALUES (?,?,?,?,?,?,?)""",
                 (datetime.now().isoformat(timespec="seconds"), u["id"] if u else None,
                  u["full_name"] if u else "σύστημα", action, entity, entity_id, str(details)[:500]))


# ------------------------------------------------------------------ πολιτική & συγκατάθεση
def policy_version():
    return get_settings().get("privacy_version") or "1"


def policy_md():
    s = get_settings()
    text = s.get("privacy_text") or DEFAULT_POLICY
    addr = f"<br>{s['school_address']}" if s.get("school_address") else ""
    contact = " · ".join(x for x in (s.get("school_phone"), s.get("school_email")) if x)
    return text.replace("{school}", s.get("school_name") or "Το φροντιστήριο") \
               .replace("{address}", addr).replace("{contact}", f"<br>{contact}" if contact else "") \
               .replace("{retention}", s.get("privacy_retention") or "ένα έτος") \
               .replace("{jitsi}", {"jaas": "(υπηρεσία JaaS της 8x8)", "self": "(server του φροντιστηρίου)"}
                        .get(s.get("jitsi_mode"), "(δημόσια υπηρεσία meet.jit.si)"))


def has_consent(user):
    return db().execute("SELECT 1 FROM consents WHERE user_id=? AND version=?",
                        (user["id"], policy_version())).fetchone() is not None


EXEMPT = {"gdpr.consent", "gdpr.privacy", "auth.logout", "auth.account", "static", "health", "push.service_worker",
          "cal.ics", "auth.login", "auth.setup", "auth.register"}


def consent_guard():
    """Μαθητές, γονείς και καθηγητές (εκτός διαχειριστή) αποδέχονται την πολιτική πριν συνεχίσουν."""
    u = getattr(g, "user", None)
    if u is None or u["is_admin"] or (request.endpoint or "") in EXEMPT or u["must_change"]:
        return None
    if get_settings().get("require_consent", "1") != "1":
        return None
    if not has_consent(u):
        if request.method != "GET":
            abort(403)
        return redirect(url_for("gdpr.consent", next=request.full_path.rstrip("?")))
    return None


@bp.route("/privacy")
def privacy():
    return render_template("gdpr/privacy.html", policy=policy_md(), version=policy_version(),
                           updated=get_settings().get("privacy_updated", ""))


@bp.route("/consent", methods=["GET", "POST"])
def consent():
    from school import my_children
    u = g.user
    kids = my_children() if u["role"] == "parent" else []
    nxt = request.args.get("next") or ""
    nxt = nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("index")
    if request.method == "POST":
        if not request.form.get("accept") or (kids and not request.form.get("guardian")):
            flash("Για να συνεχίσεις, τσέκαρε την αποδοχή.", "error")
        else:
            import security
            details = ("για: " + ", ".join(k["full_name"] for k in kids)) if kids else ""
            db().execute("INSERT INTO consents(user_id, version, accepted, ip, details) VALUES (?,?,?,?,?)",
                         (u["id"], policy_version(), datetime.now().isoformat(timespec="seconds"),
                          security.client_ip(), details))
            log("συγκατάθεση", "user", u["id"], f"πολιτική v{policy_version()} {details}")
            db().commit()
            return redirect(nxt)
    return render_template("gdpr/consent.html", policy=policy_md(), kids=kids, version=policy_version())


# ------------------------------------------------------------------ διαχειριστής
@bp.route("/gdpr", methods=["GET", "POST"])
def admin():
    if request.method == "POST":
        s = get_settings()
        text = request.form.get("privacy_text", "").strip()
        bump = bool(request.form.get("bump"))
        vals = {k: request.form.get(k, "").strip() for k in ("school_address", "school_phone", "school_email",
                                                            "privacy_retention")}
        vals["privacy_text"] = "" if text == DEFAULT_POLICY.strip() else text
        vals["require_consent"] = "1" if request.form.get("require_consent") else "0"
        if bump:
            vals["privacy_version"] = str(int(s.get("privacy_version") or "1") + 1)
            vals["privacy_updated"] = datetime.now().strftime("%d/%m/%Y")
        for k, v in vals.items():
            db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?,?)", (k, v))
        log("αλλαγή πολιτικής απορρήτου", "settings", None, "νέα έκδοση" if bump else "")
        db().commit()
        flash("Αποθηκεύτηκε." + (" Όλοι οι χρήστες θα αποδεχτούν ξανά τη νέα έκδοση." if bump else ""), "ok")
        return redirect(url_for("gdpr.admin"))
    q = request.args.get("q", "").strip()
    rows = db().execute(f"""SELECT u.*, (SELECT MAX(accepted) FROM consents c WHERE c.user_id=u.id AND c.version=?)
                            AS consented FROM users u WHERE u.role IN ('student','parent')
                            {"AND u.full_name LIKE ?" if q else ""} ORDER BY u.role DESC, u.full_name""",
                        (policy_version(), f"%{q}%") if q else (policy_version(),)).fetchall()
    s = get_settings()
    stats = {"total": len(rows), "consented": sum(1 for r in rows if r["consented"])}
    return render_template("gdpr/admin.html", rows=rows, s=s, text=s.get("privacy_text") or DEFAULT_POLICY.strip(),
                           version=policy_version(), stats=stats, q=q)


def collect(sid):
    """Όλα τα δεδομένα ενός μαθητή (δικαίωμα πρόσβασης/φορητότητας)."""
    one = lambda q, *a: [dict(r) for r in db().execute(q, a)]  # noqa: E731
    u = db().execute("SELECT id, username, full_name, email, phone, created, last_login FROM users WHERE id=?",
                     (sid,)).fetchone()
    if not u:
        abort(404)
    return {
        "εξαγωγή": datetime.now().isoformat(timespec="seconds"),
        "μαθητής": dict(u),
        "γονείς": one("""SELECT u.full_name, u.username, u.email, u.phone, pl.relation FROM parent_links pl
                         JOIN users u ON u.id=pl.parent_id WHERE pl.student_id=?""", sid),
        "τμήματα": one("""SELECT c.name AS τμήμα, s.name AS μάθημα, e.enrolled AS εγγραφή FROM enrollments e
                          JOIN classes c ON c.id=e.class_id JOIN subjects s ON s.id=c.subject_id
                          WHERE e.student_id=?""", sid),
        "παρουσίες": one("""SELECT l.date AS ημερομηνία, s.name AS μάθημα, a.status AS κατάσταση, a.note AS σημείωση
                            FROM attendance a JOIN lessons l ON l.id=a.lesson_id JOIN classes c ON c.id=l.class_id
                            JOIN subjects s ON s.id=c.subject_id WHERE a.student_id=? ORDER BY l.date""", sid),
        "βαθμοί": one("""SELECT a.date AS ημερομηνία, s.name AS μάθημα, a.title AS αξιολόγηση, a.kind AS είδος,
                         g.value AS βαθμός, a.max_value AS άριστα, g.comment AS σχόλιο FROM grades g
                         JOIN assessments a ON a.id=g.assessment_id JOIN classes c ON c.id=g.class_id
                         JOIN subjects s ON s.id=c.subject_id WHERE g.student_id=? ORDER BY a.date""", sid),
        "αξιολογήσεις": one("""SELECT e.period AS περίοδος, s.name AS μάθημα, e.participation, e.consistency,
                               e.understanding, e.progress, e.comment AS σχόλιο FROM evaluations e
                               JOIN classes c ON c.id=e.class_id JOIN subjects s ON s.id=c.subject_id
                               WHERE e.student_id=?""", sid),
        "εργασίες": one("""SELECT a.title AS εργασία, sb.text AS κείμενο, sb.filename AS αρχείο, sb.submitted AS υποβολή,
                           sb.grade AS βαθμός, sb.feedback AS σχόλιο FROM submissions sb
                           JOIN assignments a ON a.id=sb.assignment_id WHERE sb.student_id=?""", sid),
        "τεστ": one("""SELECT q.title AS τεστ, a.started AS έναρξη, a.submitted AS υποβολή, a.score AS βαθμός,
                       a.answers AS απαντήσεις FROM quiz_attempts a JOIN quizzes q ON q.id=a.quiz_id
                       WHERE a.student_id=?""", sid),
        "αναφορές_προόδου": one("SELECT label, start, end, general, published FROM reports WHERE student_id=?", sid),
        "χρεώσεις": one("SELECT title AS περιγραφή, amount AS ποσό, due AS προθεσμία FROM charges WHERE student_id=?",
                        sid),
        "πληρωμές": one("""SELECT paid_on AS ημερομηνία, amount AS ποσό, method AS τρόπος, receipt_no AS απόδειξη
                           FROM payments WHERE student_id=?""", sid),
        "μηνύματα": one("""SELECT t.subject AS θέμα, m.created AS ημερομηνία, u.full_name AS αποστολέας, m.body AS κείμενο
                           FROM threads t JOIN messages m ON m.thread_id=t.id LEFT JOIN users u ON u.id=m.sender_id
                           WHERE t.student_id=? ORDER BY m.id""", sid),
        "ειδοποιήσεις": one("SELECT created, title, body FROM notifications WHERE user_id=?", sid),
        "συγκαταθέσεις": one("""SELECT u.full_name AS χρήστης, c.version AS έκδοση, c.accepted AS αποδοχή, c.details
                                FROM consents c JOIN users u ON u.id=c.user_id WHERE c.user_id=? OR c.user_id IN
                                (SELECT parent_id FROM parent_links WHERE student_id=?)""", sid, sid),
    }


def export_zip(sid):
    from school import SUBMIT_DIR
    data = collect(sid)
    name = data["μαθητής"]["full_name"]
    md = [f"# Δεδομένα: {name}", f"Εξαγωγή: {data['εξαγωγή']} · {get_settings().get('school_name') or ''}", ""]
    for k, rows in data.items():
        if k in ("εξαγωγή", "μαθητής"):
            continue
        md.append(f"## {k.replace('_', ' ').capitalize()} ({len(rows)})")
        if rows:
            cols = list(rows[0].keys())
            md.append("| " + " | ".join(cols) + " |")
            md.append("|" + "---|" * len(cols))
            for r in rows:
                md.append("| " + " | ".join(str(r[c] if r[c] is not None else "").replace("|", "/")
                                            .replace("\n", " ")[:200] for c in cols) + " |")
        md.append("")
    html = render_template("gdpr/export.html", body=render.to_html("\n".join(md)), name=name)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("dedomena.json", json.dumps(data, ensure_ascii=False, indent=2, default=str))
        z.writestr("dedomena.html", html)
        z.writestr("DIAVASE.txt", "dedomena.html: ανοίγει σε browser για ανάγνωση/εκτύπωση.\n"
                                  "dedomena.json: όλα τα δεδομένα σε μηχαναγνώσιμη μορφή (φορητότητα, άρθρο 20 ΓΚΠΔ).\n"
                                  "ergasies/: τα αρχεία εργασιών που ανέβασε ο/η μαθητής/τρια.\n")
        for r in db().execute("SELECT filename, stored_name FROM submissions WHERE student_id=? AND stored_name IS NOT NULL",
                              (sid,)):
            p = os.path.join(SUBMIT_DIR, r["stored_name"])
            if os.path.exists(p):
                z.write(p, f"ergasies/{r['stored_name'][:8]}_{r['filename']}")
    buf.seek(0)
    log("εξαγωγή δεδομένων", "student", sid, name)
    db().commit()
    from auth import translit
    return send_file(buf, mimetype="application/zip", as_attachment=True,
                     download_name=f"dedomena_{translit(name).replace(' ', '_') or sid}.zip")


@bp.route("/gdpr/student/<int:sid>")
def student(sid):
    from school import parents_of
    st = db().execute("SELECT * FROM users WHERE id=? AND role='student'", (sid,)).fetchone()
    if not st:
        abort(404)
    counts = {k: len(v) for k, v in collect(sid).items() if isinstance(v, list)}
    consents = collect(sid)["συγκαταθέσεις"]
    return render_template("gdpr/student.html", st=st, counts=counts, parents=parents_of(sid), consents=consents)


@bp.route("/gdpr/student/<int:sid>/export")
def export(sid):
    return export_zip(sid)


@bp.post("/gdpr/student/<int:sid>/erase")
def erase(sid):
    """Πλήρης διαγραφή ή ανωνυμοποίηση (κρατά βαθμούς/οικονομικά χωρίς στοιχεία ταυτότητας)."""
    from school import SUBMIT_DIR, parents_of
    st = db().execute("SELECT * FROM users WHERE id=? AND role='student'", (sid,)).fetchone()
    if not st:
        abort(404)
    if request.form.get("confirm", "").strip() != st["full_name"].strip():
        flash("Για επιβεβαίωση γράψε ακριβώς το ονοματεπώνυμο του μαθητή.", "error")
        return redirect(url_for("gdpr.student", sid=sid))
    mode = request.form.get("mode")
    parents = parents_of(sid)
    for r in db().execute("SELECT stored_name FROM submissions WHERE student_id=? AND stored_name IS NOT NULL", (sid,)):
        try:
            os.remove(os.path.join(SUBMIT_DIR, r["stored_name"]))
        except OSError:
            pass
    if mode == "delete":
        db().execute("DELETE FROM users WHERE id=?", (sid,))
        log("διαγραφή μαθητή", "student", sid, "πλήρης διαγραφή")
    else:
        db().execute("""UPDATE users SET full_name=?, username=?, email='', phone='', active=0, cal_token=NULL,
                        password_hash=? WHERE id=?""",
                     (f"Ανώνυμος μαθητής #{sid}", f"deleted-{sid}-{secrets.token_hex(3)}",
                      generate_password_hash(secrets.token_urlsafe(16)), sid))
        for t in ("submissions", "push_subs", "notifications"):
            db().execute(f"DELETE FROM {t} WHERE {'user_id' if t in ('push_subs', 'notifications') else 'student_id'}=?",
                         (sid,))
        db().execute("UPDATE quiz_attempts SET answers='{}' WHERE student_id=?", (sid,))
        db().execute("DELETE FROM parent_links WHERE student_id=?", (sid,))
        db().execute("DELETE FROM threads WHERE student_id=?", (sid,))
        db().execute("UPDATE grades SET comment='' WHERE student_id=?", (sid,))
        db().execute("UPDATE evaluations SET comment='' WHERE student_id=?", (sid,))
        db().execute("UPDATE attendance SET note='' WHERE student_id=?", (sid,))
        log("ανωνυμοποίηση μαθητή", "student", sid, "")
    n_par = 0
    if request.form.get("parents"):
        for p in parents:
            other = db().execute("SELECT COUNT(*) FROM parent_links WHERE parent_id=? AND student_id<>?",
                                 (p["id"], sid)).fetchone()[0]
            if not other:
                db().execute("DELETE FROM users WHERE id=?", (p["id"],))
                n_par += 1
        if n_par:
            log("διαγραφή γονέα", "parent", None, f"{n_par} λογαριασμοί")
    db().commit()
    flash(("Ο μαθητής διαγράφηκε οριστικά." if mode == "delete" else "Τα στοιχεία ταυτότητας του μαθητή διαγράφηκαν "
           "(ανωνυμοποίηση).") + (f" Διαγράφηκαν και {n_par} λογαριασμοί γονέων." if n_par else ""), "ok")
    return redirect(url_for("gdpr.admin"))


@bp.route("/audit")
def audit():
    q, who, act = request.args.get("q", "").strip(), request.args.get("who", type=int), request.args.get("act", "")
    page = max(1, request.args.get("page", 1, type=int))
    where, args = [], []
    if q:
        where.append("(details LIKE ? OR action LIKE ? OR user_name LIKE ?)")
        args += [f"%{q}%"] * 3
    if who:
        where.append("user_id=?")
        args.append(who)
    if act:
        where.append("action=?")
        args.append(act)
    sql = "FROM audit" + (" WHERE " + " AND ".join(where) if where else "")
    total = db().execute("SELECT COUNT(*) " + sql, args).fetchone()[0]
    rows = db().execute("SELECT * " + sql + " ORDER BY id DESC LIMIT 100 OFFSET ?", [*args, (page - 1) * 100]).fetchall()
    actions = [r[0] for r in db().execute("SELECT DISTINCT action FROM audit ORDER BY action")]
    users = db().execute("""SELECT DISTINCT user_id, user_name FROM audit WHERE user_id IS NOT NULL
                            ORDER BY user_name""").fetchall()
    return render_template("gdpr/audit.html", rows=rows, total=total, page=page, actions=actions, users=users,
                           q=q, who=who, act=act)


# ------------------------------------------------------------------ γονέας
@bp.route("/parent/child/<int:sid>/export")
def parent_export(sid):
    from school import my_children
    if sid not in {k["id"] for k in my_children()}:
        abort(403)
    return export_zip(sid)


def init_app(app):
    app.register_blueprint(bp)
    app.before_request(consent_guard)

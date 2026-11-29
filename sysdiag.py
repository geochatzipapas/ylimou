"""Έλεγχος συστήματος και λίστα πιλοτικής χρήσης (διαχειριστής)."""
import importlib
import json
import os
import shutil
import sys
import time
from datetime import datetime

from flask import Blueprint, flash, g, jsonify, redirect, render_template, request, url_for

import ai
import backup
from db import DATA_DIR, DB_PATH, get_db, get_settings

bp = Blueprint("sys", __name__)

PILOT = [
    ("setup", "Βασικά", "Συμπλήρωσα όνομα/στοιχεία φροντιστηρίου και έλεγξα την πολιτική απορρήτου (🔒 Προσωπικά δεδομένα)."),
    ("ai", "Βασικά", "Ρύθμισα το AI και πέρασε η δοκιμή παρακάτω."),
    ("ai_check", "Βασικά", "Έφτιαξα σημειώσεις και ένα διαγώνισμα σε 2 μαθήματα και έλεγξα με προσοχή τις λύσεις."),
    ("online", "Βασικά", "Η εφαρμογή είναι online με https (Cloudflare Tunnel ή server) και ανοίγει από κινητό εκτός φροντιστηρίου."),
    ("email", "Βασικά", "Πέρασε η δοκιμή email (ή αποφάσισα να χρησιμοποιώ μόνο ειδοποιήσεις στην εφαρμογή)."),
    ("import", "Πιλοτικό τμήμα", "Πέρασα ένα τμήμα (μαθητές + γονείς) από Excel και τύπωσα τις κάρτες σύνδεσης."),
    ("install", "Πιλοτικό τμήμα", "Οι γονείς/μαθητές συνδέθηκαν, έδωσαν συγκατάθεση και ενεργοποίησαν ειδοποιήσεις στο κινητό."),
    ("attendance", "1η εβδομάδα", "Περνάω παρουσίες σε κάθε μάθημα και ένας γονέας επιβεβαίωσε ότι πήρε ειδοποίηση απουσίας."),
    ("schedule", "1η εβδομάδα", "Έβαλα πρόγραμμα τμήματος και μία ανακοίνωση· στάλθηκε και ένα μήνυμα γονέα ↔ καθηγητή."),
    ("quiz", "2η εβδομάδα", "Έγινε ένα online τεστ με αυτόματη διόρθωση και πέρασε σωστά στο βαθμολόγιο."),
    ("omr", "2η εβδομάδα", "Έγινε ένα έντυπο τεστ με διόρθωση από φωτογραφία."),
    ("practice", "2η εβδομάδα", "Τουλάχιστον 3 μαθητές έκαναν εξάσκηση από τα λάθη τους."),
    ("fees", "3η εβδομάδα", "Έγινε χρέωση μήνα και καταχωρίστηκαν πληρωμές με αποδείξεις."),
    ("report", "3η εβδομάδα", "Δημοσιεύτηκε ένας έλεγχος προόδου σε γονείς."),
    ("backup", "3η εβδομάδα", "Κατέβασα πλήρες αντίγραφο ασφαλείας και το φύλαξα εκτός υπολογιστή."),
    ("feedback", "Τέλος", "Ρώτησα τουλάχιστον 3 γονείς και 3 μαθητές τι τους δυσκόλεψε και κράτησα σημειώσεις παρακάτω."),
]


def db():
    return get_db()


def _pkg(name):
    try:
        m = importlib.import_module(name)
        return getattr(m, "__version__", "εγκατεστημένο")
    except Exception:  # noqa: BLE001
        return None


def checks():
    s = get_settings()
    out = []

    def add(group, title, status, msg, fix=""):
        out.append({"group": group, "title": title, "status": status, "msg": msg, "fix": fix})

    # ---- λογισμικό
    v = sys.version_info
    add("Λογισμικό", "Python", "ok" if v >= (3, 10) else "warn", f"{v.major}.{v.minor}.{v.micro}",
        "" if v >= (3, 10) else "Προτείνεται Python 3.10 ή νεότερη.")
    for mod, label, need in [("docx", "Word (python-docx)", "fail"), ("pdfplumber", "PDF", "fail"),
                             ("openpyxl", "Excel (εισαγωγή)", "warn"), ("cryptography", "Ειδοποιήσεις push", "warn"),
                             ("cv2", "Διόρθωση από φωτογραφία (OpenCV)", "warn"), ("waitress", "Server παραγωγής", "warn")]:
        ver = _pkg(mod)
        add("Λογισμικό", label, "ok" if ver else need, ver or "λείπει",
            "" if ver else "Τρέξε ξανά το run.bat / run.sh (εγκαθιστά τα requirements.txt).")
    # ---- πρόσβαση
    secure = request.is_secure or (s.get("public_url") or "").startswith("https://")
    add("Πρόσβαση", "Ασφαλής σύνδεση (https)", "ok" if secure else "warn",
        "Ναι" if secure else "Όχι – η εφαρμογή τρέχει με http",
        "" if secure else "Χωρίς https δεν λειτουργούν εγκατάσταση στο κινητό και ειδοποιήσεις push (ενότητα 20 των οδηγιών).")
    add("Πρόσβαση", "Δημόσια διεύθυνση", "ok" if s.get("public_url") else "warn", s.get("public_url") or "δεν έχει οριστεί",
        "" if s.get("public_url") else "Ρυθμίσεις → «Δημόσια διεύθυνση», για σωστά QR και συνδέσμους.")
    env_secret = bool(os.environ.get("YLIMOU_SECRET"))
    add("Πρόσβαση", "Μυστικό κλειδί συνδέσεων", "ok" if env_secret or not secure else "warn",
        "από μεταβλητή περιβάλλοντος" if env_secret else "αυτόματο (αποθηκευμένο στη βάση)",
        "" if env_secret or not secure else "Σε server ορίσε YLIMOU_SECRET στο .env.")
    # ---- υπηρεσίες
    add("Υπηρεσίες", "AI", "ok" if ai.available(s) else "fail", ai.provider_name(s),
        "" if ai.available(s) else "Ρυθμίσεις → βάλε κλειδί Gemini ή Grok.")
    smtp = bool(s.get("smtp_host"))
    add("Υπηρεσίες", "Email", "ok" if smtp else "warn", s.get("smtp_host") or "δεν έχει ρυθμιστεί",
        "" if smtp else "Χωρίς email οι γονείς ειδοποιούνται μόνο μέσα στην εφαρμογή/push.")
    subs = db().execute("SELECT COUNT(DISTINCT user_id) FROM push_subs").fetchone()[0]
    add("Υπηρεσίες", "Ειδοποιήσεις push", "ok" if subs else "info", f"{subs} χρήστες με ενεργές ειδοποιήσεις", "")
    # ---- δεδομένα & αντίγραφα
    bl = backup.list_backups()
    if bl:
        age = (time.time() - os.path.getmtime(os.path.join(backup.BACKUP_DIR, bl[0]["name"]))) / 3600
        add("Δεδομένα", "Τελευταίο αντίγραφο ασφαλείας", "ok" if age < 48 else "warn",
            f"{bl[0]['time']} ({len(bl)} αντίγραφα)", "" if age < 48 else "Έλεγξε ότι η εφαρμογή μένει ανοιχτή ή κάνε αντίγραφο τώρα.")
    else:
        add("Δεδομένα", "Αντίγραφα ασφαλείας", "warn", "κανένα ακόμη", "💾 Αντίγραφα ασφαλείας → «Αντίγραφο τώρα».")
    size = os.path.getsize(DB_PATH) / 1024 / 1024 if os.path.exists(DB_PATH) else 0
    ok = db().execute("PRAGMA quick_check").fetchone()[0]
    add("Δεδομένα", "Βάση δεδομένων", "ok" if ok == "ok" else "fail", f"{size:.1f} MB · έλεγχος: {ok}",
        "" if ok == "ok" else "Κάνε επαναφορά από αντίγραφο ασφαλείας.")
    free = shutil.disk_usage(DATA_DIR).free / 1024 ** 3
    add("Δεδομένα", "Ελεύθερος χώρος δίσκου", "ok" if free > 1 else "warn", f"{free:.1f} GB")
    # ---- ποιότητα δεδομένων
    q = lambda sql: db().execute(sql).fetchone()[0]  # noqa: E731
    n = q("SELECT COUNT(*) FROM users WHERE role='student' AND active=1 AND id NOT IN (SELECT student_id FROM enrollments)")
    add("Μαθητές & γονείς", "Μαθητές χωρίς τμήμα", "ok" if not n else "info", str(n))
    n = q("SELECT COUNT(*) FROM users WHERE role='student' AND active=1 AND id NOT IN (SELECT student_id FROM parent_links)")
    add("Μαθητές & γονείς", "Μαθητές χωρίς συνδεδεμένο γονέα", "ok" if not n else "warn", str(n),
        "" if not n else "Οι γονείς τους δεν παίρνουν ειδοποιήσεις απουσιών/βαθμών.")
    n = q("SELECT COUNT(*) FROM users WHERE role='parent' AND active=1 AND (email IS NULL OR email='')")
    add("Μαθητές & γονείς", "Γονείς χωρίς email", "ok" if not n else "info", str(n))
    n = q("SELECT COUNT(*) FROM users WHERE role IN ('parent','student') AND active=1 AND last_login IS NULL")
    add("Μαθητές & γονείς", "Δεν έχουν συνδεθεί ποτέ", "ok" if not n else "info", str(n))
    return out


@bp.route("/systima", methods=["GET", "POST"])
def index():
    s = get_settings()
    state = json.loads(s.get("pilot_checks") or "{}")
    if request.method == "POST":
        state = {k: True for k, _, _ in PILOT if request.form.get(k)}
        for key, val in (("pilot_checks", json.dumps(state)), ("pilot_notes", request.form.get("notes", ""))):
            db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?,?)", (key, val))
        db().commit()
        flash("Αποθηκεύτηκε.", "ok")
        return redirect(url_for("sys.index") + "#pilot")
    groups = {}
    for c in checks():
        groups.setdefault(c["group"], []).append(c)
    pilot = {}
    for k, grp, text in PILOT:
        pilot.setdefault(grp, []).append((k, text, state.get(k)))
    done = sum(1 for k, _, _ in PILOT if state.get(k))
    return render_template("sys/index.html", groups=groups, pilot=pilot, done=done, total=len(PILOT),
                           notes=s.get("pilot_notes", ""), admin_email=g.user["email"])


@bp.post("/systima/test/ai")
def test_ai():
    t = time.time()
    try:
        text, prov = ai.ask(get_settings(), "Απάντησε μόνο με τη λέξη: ΕΝΤΑΞΕΙ")
        return jsonify({"ok": True, "msg": f"✓ {ai.PROVIDERS.get(prov, prov)} απάντησε «{text.strip()[:40]}» σε "
                                           f"{time.time() - t:.1f} δευτ."})
    except ai.AIError as e:
        return jsonify({"ok": False, "msg": f"✗ {e}"})


@bp.post("/systima/test/email")
def test_email():
    from school import _send_email
    s = get_settings()
    to = request.form.get("to", "").strip()
    if not s.get("smtp_host"):
        return jsonify({"ok": False, "msg": "✗ Δεν έχει ρυθμιστεί SMTP (Ρυθμίσεις → Email)."})
    if "@" not in to:
        return jsonify({"ok": False, "msg": "✗ Γράψε διεύθυνση email."})
    try:
        _send_email(s, to, "ΎληΜου – δοκιμαστικό email", "Αν διαβάζεις αυτό, τα email της εφαρμογής λειτουργούν.\n"
                    f"{datetime.now():%d/%m/%Y %H:%M}", raise_errors=True)
        return jsonify({"ok": True, "msg": f"✓ Στάλθηκε στο {to}. Έλεγξε και τον φάκελο ανεπιθύμητων."})
    except Exception as e:  # noqa: BLE001
        return jsonify({"ok": False, "msg": f"✗ {e}"})


def init_app(app):
    app.register_blueprint(bp)

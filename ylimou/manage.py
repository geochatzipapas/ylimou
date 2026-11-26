"""Εργαλεία διαχείρισης ΎληΜου από τη γραμμή εντολών.

    python manage.py reset-password <όνομα_χρήστη>   νέος κωδικός (π.χ. αν ξέχασες τον κωδικό διαχειριστή)
    python manage.py make-admin <όνομα_χρήστη>       κάνει έναν καθηγητή διαχειριστή
    python manage.py backup                          αντίγραφο ασφαλείας της βάσης στον φάκελο backups/
    python manage.py info                            πλήθος χρηστών, τμημάτων, εγγράφων

Στα Windows:  .venv\\Scripts\\python manage.py backup
Σε Mac/Linux: .venv/bin/python manage.py backup
"""
import getpass
import os
import sqlite3
import sys
from datetime import datetime

from werkzeug.security import generate_password_hash

from db import BASE_DIR, DB_PATH, init_db


def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def reset_password(username):
    c = conn()
    u = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    if not u:
        sys.exit(f"Δεν βρέθηκε χρήστης «{username}».")
    pw = getpass.getpass("Νέος κωδικός (τουλάχιστον 6 χαρακτήρες): ")
    if len(pw) < 6 or pw != getpass.getpass("Επανάληψη: "):
        sys.exit("Ο κωδικός είναι μικρός ή δεν ταιριάζει.")
    c.execute("UPDATE users SET password_hash=?, must_change=0, active=1 WHERE id=?", (generate_password_hash(pw), u["id"]))
    c.commit()
    print(f"Ο κωδικός του «{username}» ({u['full_name']}) άλλαξε.")


def make_admin(username):
    c = conn()
    n = c.execute("UPDATE users SET is_admin=1, active=1 WHERE username=? AND role='teacher'", (username,)).rowcount
    c.commit()
    print("Έγινε διαχειριστής." if n else "Δεν βρέθηκε καθηγητής με αυτό το όνομα χρήστη.")


def backup():
    os.makedirs(os.path.join(BASE_DIR, "backups"), exist_ok=True)
    dest = os.path.join(BASE_DIR, "backups", f"ylimou-{datetime.now():%Y-%m-%d_%H%M}.db")
    src = sqlite3.connect(DB_PATH)
    out = sqlite3.connect(dest)
    src.backup(out)
    out.close()
    src.close()
    print(f"Αντίγραφο ασφαλείας: {dest}")
    print("Κράτα επίσης αντίγραφο του φακέλου uploads/ (αρχεία ύλης και υποβολές εργασιών).")


def info():
    c = conn()
    for label, sql in [("Καθηγητές", "SELECT COUNT(*) FROM users WHERE role='teacher'"),
                       ("Μαθητές", "SELECT COUNT(*) FROM users WHERE role='student'"),
                       ("Γονείς", "SELECT COUNT(*) FROM users WHERE role='parent'"),
                       ("Τμήματα", "SELECT COUNT(*) FROM classes"),
                       ("Έγγραφα", "SELECT COUNT(*) FROM documents"),
                       ("Ενότητες ύλης", "SELECT COUNT(*) FROM sections")]:
        print(f"{label:15} {c.execute(sql).fetchone()[0]}")
    print("Διαχειριστές:", ", ".join(r["username"] for r in c.execute("SELECT username FROM users WHERE is_admin=1")) or "—")
    print("Βάση:", DB_PATH)


if __name__ == "__main__":
    init_db()
    args = sys.argv[1:]
    if args[:1] == ["reset-password"] and len(args) == 2:
        reset_password(args[1])
    elif args[:1] == ["make-admin"] and len(args) == 2:
        make_admin(args[1])
    elif args == ["backup"]:
        backup()
    elif args == ["info"]:
        info()
    else:
        print(__doc__)

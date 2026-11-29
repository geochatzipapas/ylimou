"""Αντίγραφα ασφαλείας: αυτόματο ημερήσιο αντίγραφο της βάσης + πλήρες αντίγραφο (βάση + αρχεία) κατ' απαίτηση."""
import glob
import os
import sqlite3
import tempfile
import threading
import time
import zipfile
from datetime import datetime

from db import DATA_DIR, DB_PATH

BACKUP_DIR = os.path.join(DATA_DIR, "backups")
KEEP_AUTO = 14            # πόσα αυτόματα αντίγραφα κρατάμε
_started = False


def _snapshot(dest):
    src = sqlite3.connect(DB_PATH, timeout=30)
    out = sqlite3.connect(dest)
    src.backup(out)            # ασφαλές αντίγραφο ακόμη κι όσο η εφαρμογή τρέχει
    out.close()
    src.close()


def make_backup(tag="auto"):
    os.makedirs(BACKUP_DIR, exist_ok=True)
    dest = os.path.join(BACKUP_DIR, f"ylimou-{tag}-{datetime.now():%Y-%m-%d_%H%M%S}.db")
    _snapshot(dest)
    if tag == "auto":
        olds = sorted(glob.glob(os.path.join(BACKUP_DIR, "ylimou-auto-*.db")))
        for f in olds[:-KEEP_AUTO]:
            try:
                os.remove(f)
            except OSError:
                pass
    return dest


def list_backups():
    os.makedirs(BACKUP_DIR, exist_ok=True)
    out = []
    for f in sorted(glob.glob(os.path.join(BACKUP_DIR, "ylimou-*.db")), reverse=True):
        st = os.stat(f)
        out.append({"name": os.path.basename(f), "size": st.st_size,
                    "time": datetime.fromtimestamp(st.st_mtime).strftime("%d/%m/%Y %H:%M")})
    return out


def full_archive():
    """Zip με τη βάση και τον φάκελο uploads (για λήψη). Επιστρέφει διαδρομή προσωρινού αρχείου."""
    tmpdir = tempfile.mkdtemp(prefix="ylimou-")
    dbcopy = os.path.join(tmpdir, "ylimou.db")
    _snapshot(dbcopy)
    path = os.path.join(tmpdir, f"ylimou-full-{datetime.now():%Y-%m-%d_%H%M}.zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(dbcopy, "ylimou.db")
        up = os.path.join(DATA_DIR, "uploads")
        for root, _dirs, files in os.walk(up):
            for fn in files:
                full = os.path.join(root, fn)
                z.write(full, os.path.relpath(full, DATA_DIR))
    os.remove(dbcopy)
    return path


def _latest_auto_age():
    files = glob.glob(os.path.join(BACKUP_DIR, "ylimou-auto-*.db"))
    if not files:
        return None
    return time.time() - max(os.path.getmtime(f) for f in files)


def _loop():
    time.sleep(60)
    while True:
        try:
            age = _latest_auto_age()
            if age is None or age > 24 * 3600:
                make_backup("auto")
        except Exception as e:  # noqa: BLE001
            print(f"[backup] αποτυχία: {e}")
        time.sleep(3600)


def start_scheduler():
    """Ξεκινά (μία φορά) το νήμα για το αυτόματο ημερήσιο αντίγραφο."""
    global _started
    if _started or os.environ.get("YLIMOU_NO_BACKUP") == "1":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="ylimou-backup").start()

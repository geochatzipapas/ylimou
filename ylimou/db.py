"""Βάση δεδομένων SQLite για το ΎληΜου."""
import os
import sqlite3
from flask import g

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("YLIMOU_DB", os.path.join(BASE_DIR, "ylimou.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS subjects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    grade TEXT,
    slug TEXT,
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS materials (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'ύλη',      -- ύλη | θέματα
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS sections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    material_id INTEGER REFERENCES materials(id) ON DELETE CASCADE,
    code TEXT,
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    level INTEGER NOT NULL DEFAULT 1,
    ord INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS classes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS class_taught (
    class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    section_id INTEGER NOT NULL REFERENCES sections(id) ON DELETE CASCADE,
    taught_on TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (class_id, section_id)
);
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    class_id INTEGER REFERENCES classes(id) ON DELETE SET NULL,
    group_key TEXT,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    engine TEXT,
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    section_id INTEGER REFERENCES sections(id) ON DELETE SET NULL,
    qtype TEXT NOT NULL,
    difficulty TEXT DEFAULT 'μέτρια',
    text TEXT NOT NULL,
    options TEXT,
    answer TEXT,
    points INTEGER DEFAULT 0,
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS question_usage (
    question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    class_id INTEGER REFERENCES classes(id) ON DELETE CASCADE,
    document_id INTEGER REFERENCES documents(id) ON DELETE CASCADE,
    used_on TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS glossa_programs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    code TEXT NOT NULL,
    input TEXT DEFAULT '',
    updated TEXT DEFAULT CURRENT_TIMESTAMP
);
-- ============ λογαριασμοί και σχολική οργάνωση ============
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('teacher', 'student', 'parent')),
    full_name TEXT NOT NULL,
    email TEXT DEFAULT '',
    phone TEXT DEFAULT '',
    is_admin INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    must_change INTEGER NOT NULL DEFAULT 0,
    created TEXT DEFAULT CURRENT_TIMESTAMP,
    last_login TEXT
);
CREATE TABLE IF NOT EXISTS teacher_subjects (
    teacher_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    PRIMARY KEY (teacher_id, subject_id)
);
CREATE TABLE IF NOT EXISTS parent_links (
    parent_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    relation TEXT DEFAULT 'Γονέας',
    PRIMARY KEY (parent_id, student_id)
);
CREATE TABLE IF NOT EXISTS enrollments (
    class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    enrolled TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (class_id, student_id)
);
CREATE TABLE IF NOT EXISTS class_documents (
    class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    published TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (class_id, document_id)
);
CREATE TABLE IF NOT EXISTS assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    document_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,
    due TEXT,
    max_grade REAL NOT NULL DEFAULT 20,
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    text TEXT DEFAULT '',
    filename TEXT,
    stored_name TEXT,
    submitted TEXT DEFAULT CURRENT_TIMESTAMP,
    grade REAL,
    feedback TEXT DEFAULT '',
    graded TEXT,
    UNIQUE (assignment_id, student_id)
);
CREATE TABLE IF NOT EXISTS lessons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    hours REAL NOT NULL DEFAULT 1,
    topic TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS attendance (
    lesson_id INTEGER NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'παρών',     -- παρών | απών | δικαιολογημένη | καθυστέρηση
    note TEXT DEFAULT '',
    notified INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (lesson_id, student_id)
);
CREATE TABLE IF NOT EXISTS assessments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'διαγώνισμα',   -- διαγώνισμα | τεστ | εργασία | προφορικό
    max_value REAL NOT NULL DEFAULT 20,
    date TEXT,
    assignment_id INTEGER REFERENCES assignments(id) ON DELETE CASCADE,
    document_id INTEGER REFERENCES documents(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS grades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    assessment_id INTEGER NOT NULL REFERENCES assessments(id) ON DELETE CASCADE,
    value REAL NOT NULL,
    comment TEXT DEFAULT '',
    updated TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (assessment_id, student_id)
);
CREATE TABLE IF NOT EXISTS evaluations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    period TEXT NOT NULL,
    participation INTEGER, consistency INTEGER, understanding INTEGER, progress INTEGER,
    comment TEXT DEFAULT '',
    created TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (class_id, student_id, period)
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    body TEXT DEFAULT '',
    link TEXT DEFAULT '',
    created TEXT DEFAULT CURRENT_TIMESTAMP,
    read INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""

DEFAULT_SETTINGS = {
    "school_name": "Φροντιστήριο",
    "ai_primary": "gemini",            # gemini | grok | openai_compat | ollama
    "ai_secondary": "grok",            # εφεδρικό AI και ελεγκτής λύσεων
    "ai_review": "1",                  # διπλός έλεγχος λύσεων από το δεύτερο AI
    "gemini_key": "",
    "gemini_model": "",                # κενό = αυτόματη επιλογή
    "grok_key": "",
    "grok_model": "",
    "grok_base": "https://api.x.ai/v1",
    "openai_base": "https://api.groq.com/openai/v1",
    "openai_key": "",
    "openai_model": "",
    "ollama_url": "",
    "ollama_model": "llama3.1",
    "max_chars": "60000",
    # email για ειδοποιήσεις γονέων (προαιρετικό)
    "smtp_host": "",
    "smtp_port": "587",
    "smtp_user": "",
    "smtp_password": "",
    "smtp_from": "",
    "notify_absence": "1",
    "notify_grade": "1",
    # εγγραφή μαθητών με QR
    "public_url": "",                  # π.χ. http://192.168.1.20:5000 ή https://ylimou.mysite.gr
    "allow_signup": "1",               # οι μαθητές μπορούν να φτιάξουν μόνοι τους λογαριασμό
}


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    from catalog import GRADE, SUBJECTS
    conn = connect()
    conn.executescript(SCHEMA)
    # μετάβαση από παλιότερη έκδοση χωρίς στήλη slug
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(subjects)")}
    if "slug" not in cols:
        conn.execute("ALTER TABLE subjects ADD COLUMN slug TEXT")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_subjects_slug ON subjects(slug)")
    for table, col, ddl in (("classes", "teacher_id", "INTEGER REFERENCES users(id) ON DELETE SET NULL"),
                            ("classes", "join_code", "TEXT"),
                            ("classes", "join_open", "INTEGER NOT NULL DEFAULT 1"),
                            ("documents", "created_by", "INTEGER REFERENCES users(id) ON DELETE SET NULL"),
                            ("glossa_programs", "user_id", "INTEGER REFERENCES users(id) ON DELETE CASCADE")):
        if col not in {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_classes_join ON classes(join_code)")
    mcols = {r["name"] for r in conn.execute("PRAGMA table_info(materials)")}
    if "kind" not in mcols:
        conn.execute("ALTER TABLE materials ADD COLUMN kind TEXT NOT NULL DEFAULT 'ύλη'")
    # τα πανελλαδικά μαθήματα υπάρχουν πάντα
    for slug, info in SUBJECTS.items():
        if not conn.execute("SELECT 1 FROM subjects WHERE slug=?", (slug,)).fetchone():
            conn.execute("INSERT INTO subjects(name, grade, slug) VALUES (?, ?, ?)", (info["name"], GRADE, slug))
    # μετάβαση από την παλιά ρύθμιση ai_provider
    old = conn.execute("SELECT value FROM settings WHERE key='ai_provider'").fetchone()
    if old and not conn.execute("SELECT 1 FROM settings WHERE key='ai_primary'").fetchone():
        if old["value"] in ("gemini", "openai_compat", "ollama"):
            conn.execute("INSERT INTO settings(key, value) VALUES ('ai_primary', ?)", (old["value"],))
        if old["value"] == "ollama":
            conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES ('ollama_url', 'http://localhost:11434')")
    conn.execute("DELETE FROM settings WHERE key='ai_provider'")
    # παλιά προκαθορισμένα μοντέλα -> αυτόματη επιλογή
    conn.execute("UPDATE settings SET value='' WHERE key='gemini_model' AND value='gemini-2.5-flash'")
    conn.execute("UPDATE settings SET value='' WHERE key='openai_model' AND value='llama-3.3-70b-versatile'")
    for k, v in DEFAULT_SETTINGS.items():
        conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))
    conn.commit()
    conn.close()


def get_settings(db=None):
    db = db or get_db()
    s = dict(DEFAULT_SETTINGS)
    for row in db.execute("SELECT key, value FROM settings"):
        if row["key"] == "secret_key" or row["key"].startswith("seed:"):
            continue
        s[row["key"]] = row["value"]
    # Τα κλειδιά μπορούν να δοθούν και από μεταβλητές περιβάλλοντος
    s["gemini_key"] = os.environ.get("GEMINI_API_KEY", s["gemini_key"])
    s["openai_key"] = os.environ.get("OPENAI_COMPAT_API_KEY", s["openai_key"])
    s["grok_key"] = os.environ.get("XAI_API_KEY", s["grok_key"])
    return s


def save_settings(values, db=None):
    db = db or get_db()
    for k, v in values.items():
        if k in DEFAULT_SETTINGS:
            db.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)", (k, v))
    db.commit()

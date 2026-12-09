import sqlite3
import os
import re

DB_PATH = os.environ.get("TM_DB_PATH", "training_matrix.db")

USER_DEPARTMENTS = ["Controls", "Mechanical", "HR", "Executive"]

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def init_db():
    conn = get_db()
    cur = conn.cursor()
    
    cur.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_code TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        department TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'Technician', -- Technician, Supervisor, Admin, Viewer
        in_matrix INTEGER NOT NULL DEFAULT 1,    -- 1 = Tracked in Skill Matrix, 0 = Executive/HR Observer
        status TEXT NOT NULL DEFAULT 'Active',
        password_hash TEXT NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS topics (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        topic_code TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        category TEXT NOT NULL,
        sub_division TEXT,
        level_tier TEXT NOT NULL DEFAULT 'Level 1',
        tab_group TEXT NOT NULL,
        active INTEGER NOT NULL DEFAULT 1
    );

    CREATE TABLE IF NOT EXISTS targets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        scope_type TEXT NOT NULL,
        scope_value TEXT,
        topic_id INTEGER,
        target_level INTEGER NOT NULL DEFAULT 3,
        FOREIGN KEY (topic_id) REFERENCES topics(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS employee_skills (
        user_id INTEGER NOT NULL,
        topic_id INTEGER NOT NULL,
        current_score INTEGER NOT NULL DEFAULT 0,
        last_updated TEXT DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, topic_id),
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY (topic_id) REFERENCES topics(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS audit_trail (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        changed_by INTEGER NOT NULL,
        topic_id INTEGER NOT NULL,
        old_value INTEGER NOT NULL,
        new_value INTEGER NOT NULL,
        reason TEXT NOT NULL,
        note TEXT,
        timestamp TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY (topic_id) REFERENCES topics(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS snapshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        snapshot_label TEXT NOT NULL,
        snapshot_date TEXT NOT NULL,
        user_id INTEGER NOT NULL,
        topic_id INTEGER NOT NULL,
        score INTEGER NOT NULL,
        target_score INTEGER NOT NULL
    );
    """)

    cols = [r[1] for r in cur.execute("PRAGMA table_info(users)").fetchall()]
    if "in_matrix" not in cols:
        cur.execute("ALTER TABLE users ADD COLUMN in_matrix INTEGER NOT NULL DEFAULT 1")
    cur.execute("UPDATE users SET department = 'Controls' WHERE LOWER(TRIM(department)) = 'common'")

    conn.commit()
    conn.close()

def compute_tab_group(category, level_tier):
    cat = (category or "").strip()
    lvl = (level_tier or "").strip()
    if cat.lower() == "common":
        return "Common"
    if cat.lower() == "controls":
        return "Controls Level 2" if "2" in lvl else "Controls Level 1"
    if cat.lower() == "mechanical":
        return "Mechanical Level 2" if "2" in lvl else "Mechanical Level 1"
    return "Common"

def get_next_user_code(conn):
    rows = conn.execute("SELECT user_code FROM users").fetchall()
    max_num = 0
    for r in rows:
        m = re.match(r"^U(\d+)$", r["user_code"].strip().upper())
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"U{max_num + 1:02d}"

def get_next_topic_code(conn):
    rows = conn.execute("SELECT topic_code FROM topics").fetchall()
    max_num = 0
    for r in rows:
        m = re.match(r"^TOP-(\d+)$", r["topic_code"].strip().upper())
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"TOP-{max_num + 1:03d}"

def get_next_snapshot_label(conn):
    from datetime import date
    today_str = date.today().strftime("%Y-%m")
    rows = conn.execute("SELECT DISTINCT snapshot_label FROM snapshots").fetchall()
    max_num = 0
    for r in rows:
        m = re.match(r"^SNAP-(\d+)", (r["snapshot_label"] or "").strip().upper())
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"SNAP-{max_num + 1:03d} ({today_str})"

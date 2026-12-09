import csv
import io
from werkzeug.security import generate_password_hash
from database import get_db, init_db, compute_tab_group, USER_DEPARTMENTS

def import_seed_csv(file_stream_or_path, replace_existing=False):
    init_db()
    if isinstance(file_stream_or_path, str):
        with open(file_stream_or_path, "r", encoding="utf-8-sig") as f:
            content = f.read()
    else:
        content = file_stream_or_path.read()
        if isinstance(content, bytes):
            content = content.decode("utf-8-sig")

    reader = csv.reader(io.StringIO(content))
    rows = list(reader)

    conn = get_db()
    cur = conn.cursor()

    if replace_existing:
        cur.execute("DELETE FROM employee_skills")
        cur.execute("DELETE FROM targets")
        cur.execute("DELETE FROM topics")
        cur.execute("DELETE FROM users")

    default_pw = generate_password_hash("1234")
    section = "users"
    users_count = 0
    topics_count = 0

    for row in rows:
        if not row or all(not c.strip() for c in row):
            continue
        col0 = row[0].strip()

        if col0 == "User ID":
            section = "users"
            continue
        elif col0 == "Topic ID":
            section = "topics"
            continue
        elif col0 == "Score":
            section = "scale"
            continue

        if section == "users" and col0.startswith("U"):
            name = row[1].strip() if len(row) > 1 else col0
            raw_dept = row[2].strip() if len(row) > 2 else "Controls"
            dept = "Controls" if raw_dept.lower() == "common" else raw_dept
            if dept not in USER_DEPARTMENTS:
                dept = "Controls"
            role = row[3].strip() if len(row) > 3 else "Technician"
            status = row[4].strip() if len(row) > 4 else "Active"
            in_matrix_col = row[5].strip().lower() if len(row) > 5 and row[5].strip() else ""
            if in_matrix_col in ("no", "0", "false"):
                in_matrix = 0
            elif in_matrix_col in ("yes", "1", "true"):
                in_matrix = 1
            else:
                in_matrix = 0 if role == "Viewer" else 1

            cur.execute("""
                INSERT INTO users (user_code, name, department, role, in_matrix, status, password_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_code) DO UPDATE SET
                    name=excluded.name,
                    department=excluded.department,
                    role=excluded.role,
                    in_matrix=excluded.in_matrix,
                    status=excluded.status
            """, (col0, name, dept, role, in_matrix, status, default_pw))
            users_count += 1

        elif section == "topics" and col0.startswith("TOP-"):
            t_name = row[1].strip() if len(row) > 1 else col0
            cat = row[2].strip() if len(row) > 2 else "Common"
            sub_div = row[3].strip() if len(row) > 3 else "General"
            lvl = row[4].strip() if len(row) > 4 else "Level 1"
            active_str = row[5].strip().lower() if len(row) > 5 else "yes"
            active_val = 1 if active_str in ("yes", "1", "true", "active") else 0
            tab_group = compute_tab_group(cat, lvl)

            cur.execute("""
                INSERT INTO topics (topic_code, name, category, sub_division, level_tier, tab_group, active)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(topic_code) DO UPDATE SET
                    name=excluded.name,
                    category=excluded.category,
                    sub_division=excluded.sub_division,
                    level_tier=excluded.level_tier,
                    tab_group=excluded.tab_group,
                    active=excluded.active
            """, (col0, t_name, cat, sub_div, lvl, tab_group, active_val))
            topics_count += 1

    cur.execute("SELECT id FROM topics")
    for (tid,) in cur.fetchall():
        cur.execute("SELECT id FROM targets WHERE scope_type='default' AND topic_id=?", (tid,))
        if not cur.fetchone():
            cur.execute("INSERT INTO targets (scope_type, topic_id, target_level) VALUES ('default', ?, 3)", (tid,))

    conn.commit()
    conn.close()
    return users_count, topics_count

def export_seed_csv():
    conn = get_db()
    cur = conn.cursor()
    out = io.StringIO()
    writer = csv.writer(out)

    writer.writerow(["User ID", "Name", "Department", "Role", "Status", "In Matrix"])
    cur.execute("SELECT user_code, name, department, role, status, in_matrix FROM users WHERE status != 'Permanent Delete' ORDER BY id")
    for u in cur.fetchall():
        writer.writerow([u["user_code"], u["name"], u["department"], u["role"], u["status"], "Yes" if u["in_matrix"] else "No"])

    writer.writerow(["Topic ID", "Topic Name", "Category", "Sub-Division", "Level", "Active"])
    cur.execute("SELECT topic_code, name, category, sub_division, level_tier, active FROM topics ORDER BY id")
    for t in cur.fetchall():
        writer.writerow([t["topic_code"], t["name"], t["category"], t["sub_division"], t["level_tier"], "Yes" if t["active"] else "No"])

    writer.writerow(["Score", "Level Label", "Description", "", "", ""])
    scales = [
        ("0", "Not Familiar", "Can not perform"),
        ("1", "Basic", "Perform with help"),
        ("2", "Moderate", "Perform"),
        ("3", "Expert", "Perform effectively"),
        ("4", "Trainer level", "Can train others")
    ]
    for s in scales:
        writer.writerow([s[0], s[1], s[2], "", "", ""])

    conn.close()
    return out.getvalue()

if __name__ == "__main__":
    u, t = import_seed_csv("seed_data.csv", replace_existing=False)
    print(f"Seeded {u} users and {t} topics successfully. Default password for all users is: 1234")

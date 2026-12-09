import sqlite3
import random
import os
from datetime import datetime
from werkzeug.security import generate_password_hash

DB_PATH = os.environ.get("TM_DB_PATH", "training_matrix.db")

def populate_demo_data():
    if not os.path.exists(DB_PATH):
        print(f"Error: '{DB_PATH}' not found! Please run app.py once first so your users and topics are loaded into the database.")
        return

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # 1. Fetch active matrix technicians/users by department
    controls_users = cur.execute(
        "SELECT * FROM users WHERE status = 'Active' AND in_matrix = 1 AND LOWER(department) = 'controls' ORDER BY user_code"
    ).fetchall()
    mech_users = cur.execute(
        "SELECT * FROM users WHERE status = 'Active' AND in_matrix = 1 AND LOWER(department) = 'mechanical' ORDER BY user_code"
    ).fetchall()

    all_matrix_users = list(controls_users) + list(mech_users)
    if not all_matrix_users:
        print("No active users found in Controls or Mechanical departments with in_matrix = 1.")
        conn.close()
        return

    # 2. Fetch active topics
    topics = cur.execute("SELECT * FROM topics WHERE active = 1 ORDER BY id").fetchall()
    if not topics:
        print("No active topics found in the database.")
        conn.close()
        return

    # 3. Load effective targets (default = 3 if not overridden)
    target_rows = cur.execute("SELECT scope_type, scope_value, topic_id, target_level FROM targets").fetchall()
    default_map, cat_map, role_map, user_cat_map, user_topic_map = {}, {}, {}, {}, {}
    for r in target_rows:
        st, sv, tid, lvl = r["scope_type"], r["scope_value"], r["topic_id"], r["target_level"]
        if st == "default" and tid:
            default_map[tid] = lvl
        elif st == "category" and sv and tid:
            cat_map[(sv, tid)] = lvl
        elif st == "role" and sv and tid:
            role_map[(sv, tid)] = lvl
        elif st == "user_category" and sv:
            user_cat_map[sv] = lvl
        elif st == "user_topic" and sv:
            user_topic_map[sv] = lvl

    def get_target(u, t):
        uid, urole, tid, tgroup = u["id"], u["role"], t["id"], t["tab_group"]
        if f"{uid}:{tid}" in user_topic_map:
            return user_topic_map[f"{uid}:{tid}"]
        if f"{uid}:{tgroup}" in user_cat_map:
            return user_cat_map[f"{uid}:{tgroup}"]
        if (urole, tid) in role_map:
            return role_map[(urole, tid)]
        if (tgroup, tid) in cat_map:
            return cat_map[(tgroup, tid)]
        return default_map.get(tid, 3)

    # 4. Assign performance tiers: 2 Top Performers & 2 Lagging in each department
    user_tier = {}  # 'high', 'normal', 'lagging'
    
    def assign_dept_tiers(dept_users, dept_name):
        n = len(dept_users)
        for idx, u in enumerate(dept_users):
            if idx < 2:
                user_tier[u["id"]] = "high"
            elif idx >= n - 2 and n >= 4:
                user_tier[u["id"]] = "lagging"
            elif idx == n - 1 and n == 3:
                user_tier[u["id"]] = "lagging"
            else:
                user_tier[u["id"]] = "normal"

        highs = [u["name"] for u in dept_users if user_tier[u["id"]] == "high"]
        lags = [u["name"] for u in dept_users if user_tier[u["id"]] == "lagging"]
        norms = [u["name"] for u in dept_users if user_tier[u["id"]] == "normal"]
        print(f"--- {dept_name} Department Tiers ---")
        print(f"  Top Performers (+0.75/yr): {', '.join(highs) if highs else 'None'}")
        print(f"  Standard Pace  (+0.50/yr): {', '.join(norms) if norms else 'None'}")
        print(f"  Lagging Behind (+0.25/yr): {', '.join(lags) if lags else 'None'}")

    assign_dept_tiers(controls_users, "Controls")
    assign_dept_tiers(mech_users, "Mechanical")

    # 5. Clear old demo snapshots/skills/audit so this runs cleanly
    cur.execute("DELETE FROM snapshots")
    cur.execute("DELETE FROM employee_skills")
    cur.execute("DELETE FROM audit_trail")

    # Find an admin user id for audit log attribution
    admin_row = cur.execute("SELECT id FROM users WHERE role = 'Admin' LIMIT 1").fetchone()
    admin_id = admin_row["id"] if admin_row else all_matrix_users[0]["id"]

    # 6. Simulate 6 annual snapshots: 2021, 2022, 2023, 2024, 2025, 2026
    years = [
        (2021, "2021-11-15", "SNAP-001 (2021-11) - Baseline"),
        (2022, "2022-11-15", "SNAP-002 (2022-11) - Year 1 Review"),
        (2023, "2023-11-15", "SNAP-003 (2023-11) - Year 2 Review"),
        (2024, "2024-11-15", "SNAP-004 (2024-11) - Year 3 Review"),
        (2025, "2025-11-15", "SNAP-005 (2025-11) - Year 4 Review"),
        (2026, "2026-11-15", "SNAP-006 (2026-11) - Current"),
    ]

    rng = random.Random(42)  # Deterministic seed so demo looks crisp & realistic

    # Pre-assign a subtle topic-specific offset (-0.3 to +0.3) per user+topic
    # so individual bars/heatmaps vary naturally rather than every single topic having the exact same integer
    topic_offsets = {}
    for u in all_matrix_users:
        for t in topics:
            topic_offsets[(u["id"], t["id"])] = rng.uniform(-0.35, 0.35)

    final_scores = {}  # (uid, tid) -> 2026 score
    prev_scores = {}   # (uid, tid) -> 2025 score

    for step_idx, (yr, snap_date, snap_label) in enumerate(years):
        for u in all_matrix_users:
            tier = user_tier[u["id"]]
            # Annual growth rate: Standard = +0.5/yr, High = +0.7/yr, Lagging = +0.25/yr
            if tier == "high":
                base_start = 0.75
                annual_gain = 0.65
            elif tier == "lagging":
                base_start = 0.25
                annual_gain = 0.28
            else:
                base_start = 0.50
                annual_gain = 0.50

            for t in topics:
                # Filter relevance: Controls techs mainly grow on Common + Controls topics;
                # Mechanical techs mainly grow on Common + Mechanical topics.
                dept_lower = u["department"].strip().lower()
                tab_lower = t["tab_group"].strip().lower()
                is_relevant = (
                    "common" in tab_lower
                    or (dept_lower == "controls" and "controls" in tab_lower)
                    or (dept_lower == "mechanical" and "mechanical" in tab_lower)
                )

                if not is_relevant:
                    raw_val = 0.0
                else:
                    # Level 2 topics start slightly lower than Level 1 / Common
                    lvl_penalty = 0.35 if "level 2" in tab_lower else 0.0
                    raw_val = base_start + (step_idx * annual_gain) + topic_offsets[(u["id"], t["id"])] - lvl_penalty

                score_int = max(0, min(4, int(round(raw_val))))
                tg = get_target(u, t)

                cur.execute(
                    """
                    INSERT INTO snapshots (snapshot_label, snapshot_date, user_id, topic_id, score, target_score)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (snap_label, snap_date, u["id"], t["id"], score_int, tg)
                )

                if yr == 2025:
                    prev_scores[(u["id"], t["id"])] = score_int
                elif yr == 2026:
                    final_scores[(u["id"], t["id"])] = score_int

    # 7. Populate current employee_skills table with 2026 scores & realistic audit trail entries
    reasons = ["Training Class", "Project Work", "Mentoring", "Certification", "Customer Support", "Management Assessment"]
    for u in all_matrix_users:
        for t in topics:
            sc_2026 = final_scores.get((u["id"], t["id"]), 0)
            sc_2025 = prev_scores.get((u["id"], t["id"]), 0)
            cur.execute(
                """
                INSERT INTO employee_skills (user_id, topic_id, current_score, last_updated)
                VALUES (?, ?, ?, '2026-11-15 09:00:00')
                """,
                (u["id"], t["id"], sc_2026)
            )
            if sc_2026 > sc_2025:
                cur.execute(
                    """
                    INSERT INTO audit_trail (user_id, changed_by, topic_id, old_value, new_value, reason, note, timestamp)
                    VALUES (?, ?, ?, ?, ?, ?, ?, '2026-11-15 09:00:00')
                    """,
                    (u["id"], admin_id, t["id"], sc_2025, sc_2026, rng.choice(reasons), "Annual 2026 competency evaluation")
                )

    conn.commit()
    conn.close()
    print("\nSuccess! Populated 5-year historical snapshots (2021-2026) and current 2026 scores.")
    print("Restart or refresh your web browser to view the Analytics charts and Technician Profiles!")

if __name__ == "__main__":
    populate_demo_data()

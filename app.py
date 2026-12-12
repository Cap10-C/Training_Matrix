import os
import io
import csv
from collections import OrderedDict
from datetime import datetime, date
from functools import wraps
from flask import (
    Flask, render_template, request, redirect, url_for,
    session, flash, jsonify, Response, send_file
)
from werkzeug.security import generate_password_hash, check_password_hash
from database import (
    get_db, init_db, DB_PATH, compute_tab_group,
    get_next_user_code, get_next_topic_code, get_next_snapshot_label, USER_DEPARTMENTS
)
from seed_loader import import_seed_csv, export_seed_csv

app = Flask(__name__)
app.secret_key = os.environ.get("TM_SECRET_KEY", "training-matrix-v3-secret-key-2026")

ALL_TABS = [
    "Common",
    "Controls Level 1",
    "Controls Level 2",
    "Mechanical Level 1",
    "Mechanical Level 2"
]

COMPETENCY_SCALE = {
    0: {"label": "No Exposure", "desc": "Can not perform", "color": "bg-slate-100 text-slate-700 border-slate-300"},
    1: {"label": "Awareness", "desc": "Perform with help", "color": "bg-rose-100 text-rose-800 border-rose-300"},
    2: {"label": "Can Perform with Assistance", "desc": "Perform", "color": "bg-amber-100 text-amber-800 border-amber-300"},
    3: {"label": "Independent", "desc": "Perform effectively", "color": "bg-emerald-100 text-emerald-800 border-emerald-300"},
    4: {"label": "Expert / Trainer", "desc": "Can train others", "color": "bg-indigo-100 text-indigo-800 border-indigo-300"}
}

UPDATE_REASONS = [
    "Customer Support",
    "Training Class",
    "Project Work",
    "Mentoring",
    "Certification",
    "Self Learning",
    "Management Assessment",
    "Other"
]

def get_allowed_tabs():
    role = session.get("role")
    dept = (session.get("department") or "").strip().lower()
    if role == "Technician":
        if dept == "controls":
            return ["Common", "Controls Level 1", "Controls Level 2"]
        elif dept == "mechanical":
            return ["Common", "Mechanical Level 1", "Mechanical Level 2"]
        else:
            return ["Common"]
    return ALL_TABS

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated

def roles_required(*roles):
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if "user_id" not in session:
                return redirect(url_for("login"))
            if session.get("role") not in roles:
                flash("Access denied: insufficient permissions.", "error")
                return redirect(url_for("dashboard"))
            return f(*args, **kwargs)
        return decorated
    return decorator

def get_effective_targets(conn, users, topics):
    rows = conn.execute("SELECT scope_type, scope_value, topic_id, target_level FROM targets").fetchall()
    default_map, cat_map, role_map, user_cat_map, user_topic_map = {}, {}, {}, {}, {}

    for r in rows:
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

    effective = {}
    for u in users:
        uid = u["id"]
        urole = u["role"]
        for t in topics:
            tid = t["id"]
            tgroup = t["tab_group"]
            ut_key = f"{uid}:{tid}"
            uc_key = f"{uid}:{tgroup}"
            if ut_key in user_topic_map:
                effective[(uid, tid)] = user_topic_map[ut_key]
            elif uc_key in user_cat_map:
                effective[(uid, tid)] = user_cat_map[uc_key]
            elif (urole, tid) in role_map:
                effective[(uid, tid)] = role_map[(urole, tid)]
            elif (tgroup, tid) in cat_map:
                effective[(uid, tid)] = cat_map[(tgroup, tid)]
            else:
                effective[(uid, tid)] = default_map.get(tid, 3)
    return effective

@app.route("/login", methods=["GET", "POST"])
def login():
    init_db()
    conn = get_db()
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0 and os.path.exists("seed_data.csv"):
        conn.close()
        import_seed_csv("seed_data.csv")
        conn = get_db()

    users_list = conn.execute("SELECT user_code, name, role, status FROM users WHERE status = 'Active' ORDER BY user_code").fetchall()
    conn.close()

    if request.method == "POST":
        user_code = request.form.get("user_code", "").strip().upper()
        password = request.form.get("password", "")
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE UPPER(user_code) = ?", (user_code,)).fetchone()
        conn.close()

        if not user:
            flash("Invalid User ID.", "error")
        elif user["status"] != "Active":
            flash(f"Account is currently '{user['status']}'. Contact an Administrator.", "error")
        elif not check_password_hash(user["password_hash"], password):
            flash("Incorrect password.", "error")
        else:
            session["user_id"] = user["id"]
            session["user_code"] = user["user_code"]
            session["user_name"] = user["name"]
            session["role"] = user["role"]
            session["department"] = user["department"]
            session["in_matrix"] = user["in_matrix"]
            return redirect(url_for("dashboard"))

    return render_template("login.html", users_list=users_list)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/change_password", methods=["POST"])
@login_required
def change_password():
    current_pw = request.form.get("current_password", "")
    new_pw = request.form.get("new_password", "").strip()
    if len(new_pw) < 4:
        flash("New password must be at least 4 characters.", "error")
        return redirect(request.referrer or url_for("dashboard"))
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    if not check_password_hash(user["password_hash"], current_pw):
        conn.close()
        flash("Current password is incorrect.", "error")
        return redirect(request.referrer or url_for("dashboard"))
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new_pw), session["user_id"]))
    conn.commit()
    conn.close()
    flash("Password updated successfully.", "success")
    return redirect(request.referrer or url_for("dashboard"))

@app.route("/")
@login_required
def dashboard():
    conn = get_db()
    role = session.get("role")
    allowed_tabs = get_allowed_tabs()

    if role == "Technician":
        matrix_users = conn.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchall()
        placeholders = ",".join("?" * len(allowed_tabs))
        active_topics = conn.execute(f"SELECT * FROM topics WHERE active = 1 AND tab_group IN ({placeholders})", allowed_tabs).fetchall()
    else:
        matrix_users = conn.execute("SELECT * FROM users WHERE status = 'Active' AND in_matrix = 1").fetchall()
        active_topics = conn.execute("SELECT * FROM topics WHERE active = 1").fetchall()

    skills_rows = conn.execute("SELECT user_id, topic_id, current_score FROM employee_skills").fetchall()
    last_snap = conn.execute("SELECT snapshot_date, snapshot_label FROM snapshots ORDER BY snapshot_date DESC LIMIT 1").fetchone()

    scores = {(r["user_id"], r["topic_id"]): r["current_score"] for r in skills_rows}
    targets = get_effective_targets(conn, matrix_users, active_topics)

    total_pairs = len(matrix_users) * len(active_topics)
    sum_score = 0
    sum_gap = 0
    topics_below_target = set()
    topic_gap_totals = {t["id"]: {"name": t["name"], "tab": t["tab_group"], "gap_sum": 0, "below_count": 0} for t in active_topics}

    for u in matrix_users:
        for t in active_topics:
            sc = scores.get((u["id"], t["id"]), 0)
            tg = targets.get((u["id"], t["id"]), 3)
            gap = max(0, tg - sc)
            sum_score += sc
            sum_gap += gap
            if sc < tg:
                topics_below_target.add(t["id"])
                topic_gap_totals[t["id"]]["gap_sum"] += gap
                topic_gap_totals[t["id"]]["below_count"] += 1

    avg_score = round(sum_score / total_pairs, 2) if total_pairs else 0
    avg_gap = round(sum_gap / total_pairs, 2) if total_pairs else 0

    priority_areas = sorted(
        [v for v in topic_gap_totals.values() if v["gap_sum"] > 0],
        key=lambda x: (x["gap_sum"], x["below_count"]),
        reverse=True
    )[:6]

    if role == "Technician":
        recent_audit = conn.execute("""
            SELECT a.*, u.name as emp_name, u.user_code, c.name as changed_by_name, t.name as topic_name, t.topic_code
            FROM audit_trail a
            JOIN users u ON a.user_id = u.id
            JOIN users c ON a.changed_by = c.id
            JOIN topics t ON a.topic_id = t.id
            WHERE a.user_id = ?
            ORDER BY a.timestamp DESC LIMIT 10
        """, (session["user_id"],)).fetchall()
    else:
        recent_audit = conn.execute("""
            SELECT a.*, u.name as emp_name, u.user_code, c.name as changed_by_name, t.name as topic_name, t.topic_code
            FROM audit_trail a
            JOIN users u ON a.user_id = u.id
            JOIN users c ON a.changed_by = c.id
            JOIN topics t ON a.topic_id = t.id
            ORDER BY a.timestamp DESC LIMIT 10
        """).fetchall()

    conn.close()
    return render_template(
        "dashboard.html",
        active_users_count=len(matrix_users),
        active_topics_count=len(active_topics),
        avg_score=avg_score,
        avg_gap=avg_gap,
        topics_below_count=len(topics_below_target),
        priority_areas=priority_areas,
        last_snap=last_snap,
        recent_audit=recent_audit,
        scale=COMPETENCY_SCALE
    )

@app.route("/matrix")
@login_required
def matrix():
    allowed_tabs = get_allowed_tabs()
    tab = request.args.get("tab", "Common")
    if tab not in allowed_tabs:
        tab = allowed_tabs[0]

    role = session.get("role")
    dept_filter = request.args.get("dept", "ALL")
    user_filter = request.args.get("user_filter", "ALL")

    conn = get_db()

    all_matrix_users = conn.execute(
        "SELECT * FROM users WHERE status = 'Active' AND in_matrix = 1 ORDER BY department, user_code"
    ).fetchall()

    if role == "Technician":
        users = [u for u in all_matrix_users if u["id"] == session["user_id"]]
    else:
        users = list(all_matrix_users)
        if user_filter != "ALL" and user_filter.isdigit():
            uid_int = int(user_filter)
            users = [u for u in users if u["id"] == uid_int]
        else:
            if tab == "Common":
                dept_filter = "ALL"
            elif dept_filter != "ALL":
                users = [u for u in users if u["department"] == dept_filter]

    topics = conn.execute("SELECT * FROM topics WHERE active = 1 AND tab_group = ? ORDER BY sub_division, id", (tab,)).fetchall()
    skills_rows = conn.execute("SELECT user_id, topic_id, current_score FROM employee_skills").fetchall()
    scores = {(r["user_id"], r["topic_id"]): r["current_score"] for r in skills_rows}
    targets = get_effective_targets(conn, users, topics)
    departments = sorted(list({u["department"] for u in all_matrix_users}))
    conn.close()

    grouped_map = OrderedDict()
    for t in topics:
        sd = (t["sub_division"] or "").strip() or "General"
        if sd not in grouped_map:
            grouped_map[sd] = []
        grouped_map[sd].append(t)

    subdivision_groups = []
    for idx, (sd_name, sd_topics) in enumerate(grouped_map.items(), start=1):
        user_avgs = {}
        for u in users:
            sc_list = [scores.get((u["id"], t["id"]), 0) for t in sd_topics]
            tg_list = [targets.get((u["id"], t["id"]), 3) for t in sd_topics]
            avg_sc = round(sum(sc_list) / len(sc_list), 1) if sc_list else 0.0
            avg_tg = round(sum(tg_list) / len(tg_list), 1) if tg_list else 3.0
            user_avgs[u["id"]] = {
                "avg_score": avg_sc,
                "avg_target": avg_tg,
                "is_gap": avg_sc < avg_tg
            }
        subdivision_groups.append({
            "group_id": f"sd_{idx}",
            "name": sd_name,
            "topics": sd_topics,
            "user_avgs": user_avgs
        })

    return render_template(
        "matrix.html",
        tabs=allowed_tabs,
        current_tab=tab,
        users=users,
        all_matrix_users=all_matrix_users,
        subdivision_groups=subdivision_groups,
        scores=scores,
        targets=targets,
        scale=COMPETENCY_SCALE,
        reasons=UPDATE_REASONS,
        departments=departments,
        dept_filter=dept_filter,
        user_filter=user_filter
    )

@app.route("/api/update_skill", methods=["POST"])
@login_required
def api_update_skill():
    role = session.get("role")
    if role == "Viewer":
        return jsonify({"ok": False, "error": "Viewer accounts have read-only access."}), 403

    data = request.json or {}
    target_user_id = int(data.get("user_id", 0))
    topic_id = int(data.get("topic_id", 0))
    new_score = int(data.get("new_score", 0))
    reason = (data.get("reason") or "").strip()
    note = (data.get("note") or "").strip()[:200]

    if role == "Technician" and target_user_id != session.get("user_id"):
        return jsonify({"ok": False, "error": "Technicians can only update their own skills."}), 403

    if new_score not in (0, 1, 2, 3, 4):
        return jsonify({"ok": False, "error": "Score must be between 0 and 4."}), 400

    if reason not in UPDATE_REASONS:
        return jsonify({"ok": False, "error": "Please select a valid Update Reason from the dropdown."}), 400

    if reason == "Other" and not note:
        return jsonify({"ok": False, "error": "A brief note is required when selecting 'Other'."}), 400

    conn = get_db()
    existing = conn.execute(
        "SELECT current_score FROM employee_skills WHERE user_id = ? AND topic_id = ?",
        (target_user_id, topic_id)
    ).fetchone()
    old_score = existing["current_score"] if existing else 0

    conn.execute("""
        INSERT INTO employee_skills (user_id, topic_id, current_score, last_updated)
        VALUES (?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(user_id, topic_id) DO UPDATE SET
            current_score = excluded.current_score,
            last_updated = CURRENT_TIMESTAMP
    """, (target_user_id, topic_id, new_score))

    conn.execute("""
        INSERT INTO audit_trail (user_id, changed_by, topic_id, old_value, new_value, reason, note)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (target_user_id, session["user_id"], topic_id, old_score, new_score, reason, note))

    conn.commit()
    conn.close()
    return jsonify({"ok": True})

@app.route("/matrix/export_csv")
@login_required
def matrix_export_csv():
    allowed_tabs = get_allowed_tabs()
    tab = request.args.get("tab", "Common")
    if tab not in allowed_tabs:
        tab = allowed_tabs[0]

    conn = get_db()
    if session.get("role") == "Technician":
        users = conn.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchall()
    else:
        users = conn.execute("SELECT * FROM users WHERE status = 'Active' AND in_matrix = 1 ORDER BY user_code").fetchall()

    topics = conn.execute("SELECT * FROM topics WHERE active = 1 AND tab_group = ? ORDER BY sub_division, id", (tab,)).fetchall()
    skills_rows = conn.execute("SELECT user_id, topic_id, current_score FROM employee_skills").fetchall()
    scores = {(r["user_id"], r["topic_id"]): r["current_score"] for r in skills_rows}
    targets = get_effective_targets(conn, users, topics)
    conn.close()

    out = io.StringIO()
    writer = csv.writer(out)
    header = ["Topic ID", "Sub-Division", "Topic Name"]
    for u in users:
        header.append(f"{u['name']} ({u['user_code']}) Score")
        header.append(f"{u['user_code']} Target")
    writer.writerow(header)

    for t in topics:
        row = [t["topic_code"], t["sub_division"], t["name"]]
        for u in users:
            row.append(scores.get((u["id"], t["id"]), 0))
            row.append(targets.get((u["id"], t["id"]), 3))
        writer.writerow(row)

    return Response(
        out.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=Matrix_{tab.replace(' ', '_')}.csv"}
    )

@app.route("/targets", methods=["GET", "POST"])
@roles_required("Supervisor", "Admin")
def manage_targets():
    conn = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        target_level = int(request.form.get("target_level", 3))

        if action == "bulk_category":
            tab_group = request.form.get("tab_group")
            topics = conn.execute("SELECT id FROM topics WHERE tab_group = ?", (tab_group,)).fetchall()
            for t in topics:
                conn.execute("DELETE FROM targets WHERE scope_type='category' AND scope_value=? AND topic_id=?", (tab_group, t["id"]))
                conn.execute("INSERT INTO targets (scope_type, scope_value, topic_id, target_level) VALUES ('category', ?, ?, ?)", (tab_group, t["id"], target_level))
            flash(f"Applied Target Level {target_level} to all topics in {tab_group}.", "success")

        elif action == "bulk_role":
            role_name = request.form.get("role_name")
            tab_group = request.form.get("tab_group")
            topics = conn.execute("SELECT id FROM topics WHERE tab_group = ?", (tab_group,)).fetchall()
            for t in topics:
                conn.execute("DELETE FROM targets WHERE scope_type='role' AND scope_value=? AND topic_id=?", (role_name, t["id"]))
                conn.execute("INSERT INTO targets (scope_type, scope_value, topic_id, target_level) VALUES ('role', ?, ?, ?)", (role_name, t["id"], target_level))
            flash(f"Applied Target Level {target_level} for Role '{role_name}' in {tab_group}.", "success")

        elif action == "single_topic":
            topic_id = int(request.form.get("topic_id"))
            conn.execute("DELETE FROM targets WHERE scope_type='default' AND topic_id=?", (topic_id,))
            conn.execute("INSERT INTO targets (scope_type, topic_id, target_level) VALUES ('default', ?, ?)", (topic_id, target_level))
            flash("Updated default target for selected topic.", "success")

        elif action == "user_override":
            user_id = int(request.form.get("user_id"))
            topic_id = int(request.form.get("topic_id"))
            key = f"{user_id}:{topic_id}"
            conn.execute("DELETE FROM targets WHERE scope_type='user_topic' AND scope_value=?", (key,))
            conn.execute("INSERT INTO targets (scope_type, scope_value, topic_id, target_level) VALUES ('user_topic', ?, ?, ?)", (key, topic_id, target_level))
            flash("Saved user-specific target override.", "success")

        elif action == "delete_override":
            override_id = int(request.form.get("override_id"))
            conn.execute("DELETE FROM targets WHERE id = ?", (override_id,))
            flash("Override removed.", "success")

        conn.commit()

    users = conn.execute("SELECT * FROM users WHERE status = 'Active' AND in_matrix = 1 ORDER BY user_code").fetchall()
    topics = conn.execute("SELECT * FROM topics WHERE active = 1 ORDER BY tab_group, id").fetchall()
    overrides = conn.execute("""
        SELECT tg.id, tg.scope_type, tg.scope_value, tg.target_level, t.topic_code, t.name as topic_name
        FROM targets tg
        LEFT JOIN topics t ON tg.topic_id = t.id
        WHERE tg.scope_type IN ('user_topic', 'role', 'category')
        ORDER BY tg.id DESC LIMIT 100
    """).fetchall()
    roles = [r[0] for r in conn.execute("SELECT DISTINCT role FROM users WHERE in_matrix = 1").fetchall()]
    conn.close()

    return render_template(
        "targets.html",
        tabs=ALL_TABS,
        users=users,
        topics=topics,
        overrides=overrides,
        roles=roles,
        scale=COMPETENCY_SCALE
    )

# --- Route: Analytics (Grouped by Sub-Division with Collapsible Heat Map) ---
@app.route("/analytics")
@login_required
def analytics():
    allowed_tabs = get_allowed_tabs()
    tab = request.args.get("tab", "Common")
    if tab not in allowed_tabs:
        tab = allowed_tabs[0]

    role = session.get("role")
    dept_filter = request.args.get("dept", "ALL")
    conn = get_db()

    if role == "Technician":
        users = conn.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchall()
        placeholders = ",".join("?" * len(allowed_tabs))
        all_topics = conn.execute(f"SELECT * FROM topics WHERE active = 1 AND tab_group IN ({placeholders}) ORDER BY sub_division, id", allowed_tabs).fetchall()
    else:
        if dept_filter != "ALL":
            users = conn.execute("SELECT * FROM users WHERE status = 'Active' AND in_matrix = 1 AND department = ? ORDER BY user_code", (dept_filter,)).fetchall()
        else:
            users = conn.execute("SELECT * FROM users WHERE status = 'Active' AND in_matrix = 1 ORDER BY user_code").fetchall()
        all_topics = conn.execute("SELECT * FROM topics WHERE active = 1 ORDER BY sub_division, id").fetchall()

    tab_topics = [t for t in all_topics if t["tab_group"] == tab]
    skills_rows = conn.execute("SELECT user_id, topic_id, current_score FROM employee_skills").fetchall()
    scores = {(r["user_id"], r["topic_id"]): r["current_score"] for r in skills_rows}
    targets = get_effective_targets(conn, users, all_topics)

    # Build topic analytics items
    topic_analytics_map = {}
    for t in tab_topics:
        t_scores = [scores.get((u["id"], t["id"]), 0) for u in users]
        t_targets = [targets.get((u["id"], t["id"]), 3) for u in users]
        avg_sc = round(sum(t_scores) / len(users), 2) if users else 0
        avg_tg = round(sum(t_targets) / len(users), 2) if users else 3
        qualified_cnt = sum(1 for sc in t_scores if sc >= 3)
        expert_cnt = sum(1 for sc in t_scores if sc == 4)
        below_cnt = sum(1 for idx, sc in enumerate(t_scores) if sc < t_targets[idx])
        gap_sum = sum(max(0, t_targets[idx] - sc) for idx, sc in enumerate(t_scores))

        band = "green" if avg_sc >= avg_tg else ("yellow" if avg_sc >= (avg_tg - 1.0) else "red")
        topic_analytics_map[t["id"]] = {
            "topic_code": t["topic_code"],
            "name": t["name"],
            "sub_division": t["sub_division"] or "General",
            "avg_score": avg_sc,
            "avg_target": avg_tg,
            "qualified": qualified_cnt,
            "experts": expert_cnt,
            "below_count": below_cnt,
            "gap_sum": gap_sum,
            "band": band
        }

    # Group topics by Sub-Division for Analytics Heat Map
    grouped_topics_map = OrderedDict()
    for t in tab_topics:
        sd = (t["sub_division"] or "").strip() or "General"
        if sd not in grouped_topics_map:
            grouped_topics_map[sd] = []
        grouped_topics_map[sd].append(t)

    subdivision_analytics_groups = []
    for idx, (sd_name, sd_topics) in enumerate(grouped_topics_map.items(), start=1):
        sd_items = [topic_analytics_map[t["id"]] for t in sd_topics if t["id"] in topic_analytics_map]
        if not sd_items:
            continue
        group_avg_sc = round(sum(i["avg_score"] for i in sd_items) / len(sd_items), 2)
        group_avg_tg = round(sum(i["avg_target"] for i in sd_items) / len(sd_items), 2)
        group_qualified = sum(i["qualified"] for i in sd_items)
        group_experts = sum(i["experts"] for i in sd_items)
        group_band = "green" if group_avg_sc >= group_avg_tg else ("yellow" if group_avg_sc >= (group_avg_tg - 1.0) else "red")

        subdivision_analytics_groups.append({
            "group_id": f"anal_sd_{idx}",
            "name": sd_name,
            "avg_score": group_avg_sc,
            "avg_target": group_avg_tg,
            "qualified": group_qualified,
            "experts": group_experts,
            "band": group_band,
            "topics_list": sd_items, "topic_count": len(sd_items)
        })

    global_gaps = []
    for t in all_topics:
        gap_sum = 0
        below_cnt = 0
        for u in users:
            sc = scores.get((u["id"], t["id"]), 0)
            tg = targets.get((u["id"], t["id"]), 3)
            if sc < tg:
                gap_sum += (tg - sc)
                below_cnt += 1
        if gap_sum > 0:
            global_gaps.append({
                "topic_code": t["topic_code"],
                "name": t["name"],
                "tab_group": t["tab_group"],
                "sub_division": t["sub_division"],
                "gap_sum": gap_sum,
                "below_count": below_cnt
            })
    global_gaps.sort(key=lambda x: (x["gap_sum"], x["below_count"]), reverse=True)

    all_matrix_users_for_dept = conn.execute("SELECT * FROM users WHERE status = 'Active' AND in_matrix = 1").fetchall()
    departments = sorted(list({u["department"] for u in all_matrix_users_for_dept}))

    if role == "Technician":
        snap_rows = conn.execute("""
            SELECT snapshot_label, snapshot_date,
                   ROUND(AVG(score), 2) as avg_score,
                   ROUND(AVG(MAX(0, target_score - score)), 2) as avg_gap,
                   ROUND(100.0 * SUM(CASE WHEN score >= target_score THEN 1 ELSE 0 END) / COUNT(*), 1) as readiness_pct
            FROM snapshots
            WHERE snapshot_date >= date('now', '-5 years') AND user_id = ?
            GROUP BY snapshot_label, snapshot_date
            ORDER BY snapshot_date ASC
        """, (session["user_id"],)).fetchall()
    else:
        if dept_filter != "ALL":
            snap_rows = conn.execute("""
                SELECT s.snapshot_label, s.snapshot_date,
                       ROUND(AVG(s.score), 2) as avg_score,
                       ROUND(AVG(MAX(0, s.target_score - s.score)), 2) as avg_gap,
                       ROUND(100.0 * SUM(CASE WHEN s.score >= s.target_score THEN 1 ELSE 0 END) / COUNT(*), 1) as readiness_pct
                FROM snapshots s
                JOIN users u ON s.user_id = u.id
                WHERE s.snapshot_date >= date('now', '-5 years') AND u.department = ?
                GROUP BY s.snapshot_label, s.snapshot_date
                ORDER BY s.snapshot_date ASC
            """, (dept_filter,)).fetchall()
        else:
            snap_rows = conn.execute("""
                SELECT snapshot_label, snapshot_date,
                       ROUND(AVG(score), 2) as avg_score,
                       ROUND(AVG(MAX(0, target_score - score)), 2) as avg_gap,
                       ROUND(100.0 * SUM(CASE WHEN score >= target_score THEN 1 ELSE 0 END) / COUNT(*), 1) as readiness_pct
                FROM snapshots
                WHERE snapshot_date >= date('now', '-5 years')
                GROUP BY snapshot_label, snapshot_date
                ORDER BY snapshot_date ASC
            """).fetchall()
    next_snapshot_label = get_next_snapshot_label(conn)
    conn.close()

    return render_template(
        "analytics.html",
        tabs=allowed_tabs,
        current_tab=tab,
        subdivision_analytics_groups=subdivision_analytics_groups,
        global_gaps=global_gaps[:25],
        snapshots=[dict(r) for r in snap_rows],
        total_users=len(users),
        next_snapshot_label=next_snapshot_label,
        departments=departments,
        dept_filter=dept_filter
    )

@app.route("/analytics/take_snapshot", methods=["POST"])
@roles_required("Supervisor", "Admin")
def take_snapshot():
    today = date.today()
    conn = get_db()
    auto_label = get_next_snapshot_label(conn)
    custom_note = (request.form.get("snapshot_note") or "").strip()
    label = f"{auto_label} - {custom_note}" if custom_note else auto_label

    # Double-check uniqueness so an existing snapshot is never overwritten
    if conn.execute("SELECT 1 FROM snapshots WHERE snapshot_label = ?", (label,)).fetchone():
        label = f"{label} ({datetime.now().strftime('%H:%M:%S')})"

    users = conn.execute("SELECT * FROM users WHERE status = 'Active' AND in_matrix = 1").fetchall()
    topics = conn.execute("SELECT * FROM topics WHERE active = 1").fetchall()
    skills_rows = conn.execute("SELECT user_id, topic_id, current_score FROM employee_skills").fetchall()
    scores = {(r["user_id"], r["topic_id"]): r["current_score"] for r in skills_rows}
    targets = get_effective_targets(conn, users, topics)

    for u in users:
        for t in topics:
            sc = scores.get((u["id"], t["id"]), 0)
            tg = targets.get((u["id"], t["id"]), 3)
            conn.execute("""
                INSERT INTO snapshots (snapshot_label, snapshot_date, user_id, topic_id, score, target_score)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (label, today.isoformat(), u["id"], t["id"], sc, tg))

    conn.commit()
    conn.close()
    flash(f"Snapshot '{label}' recorded safely without overwriting previous history.", "success")
    return redirect(url_for("analytics"))

@app.route("/audit")
@login_required
def audit_log():
    conn = get_db()
    if session.get("role") == "Technician":
        logs = conn.execute("""
            SELECT a.*, u.name as emp_name, u.user_code, c.name as changed_by_name, t.name as topic_name, t.topic_code
            FROM audit_trail a
            JOIN users u ON a.user_id = u.id
            JOIN users c ON a.changed_by = c.id
            JOIN topics t ON a.topic_id = t.id
            WHERE a.user_id = ?
            ORDER BY a.timestamp DESC LIMIT 200
        """, (session["user_id"],)).fetchall()
    else:
        logs = conn.execute("""
            SELECT a.*, u.name as emp_name, u.user_code, c.name as changed_by_name, t.name as topic_name, t.topic_code
            FROM audit_trail a
            JOIN users u ON a.user_id = u.id
            JOIN users c ON a.changed_by = c.id
            JOIN topics t ON a.topic_id = t.id
            ORDER BY a.timestamp DESC LIMIT 300
        """).fetchall()
    conn.close()
    return render_template("audit.html", logs=logs, scale=COMPETENCY_SCALE)

@app.route("/admin")
@roles_required("Admin")
def admin_panel():
    conn = get_db()
    users = conn.execute("SELECT * FROM users WHERE status != 'Permanent Delete' ORDER BY id").fetchall()
    next_user_code = get_next_user_code(conn)
    conn.close()
    return render_template(
        "admin.html",
        users=users,
        user_departments=USER_DEPARTMENTS,
        next_user_code=next_user_code
    )

@app.route("/admin/topics")
@roles_required("Admin")
def admin_topics():
    conn = get_db()
    topics = conn.execute("SELECT * FROM topics ORDER BY id").fetchall()
    target_rows = conn.execute(
        "SELECT topic_id, target_level FROM targets WHERE scope_type = 'default' AND topic_id IS NOT NULL"
    ).fetchall()
    default_targets = {r["topic_id"]: r["target_level"] for r in target_rows}

    sub_divisions = sorted(list({(t["sub_division"] or "General").strip() for t in topics}))

    grouped_map = OrderedDict()
    for t in topics:
        sd = (t["sub_division"] or "").strip() or "General"
        grouped_map.setdefault(sd, []).append(t)

    subdivision_groups = [
        {
            "group_id": f"tgrp_{idx}",
            "name": sd_name,
            "topics": sd_topics,
        }
        for idx, (sd_name, sd_topics) in enumerate(grouped_map.items(), start=1)
    ]

    next_topic_code = get_next_topic_code(conn)
    conn.close()
    return render_template(
        "admin_topics.html",
        topics=topics,
        subdivision_groups=subdivision_groups,
        default_targets=default_targets,
        sub_divisions=sub_divisions,
        tabs=ALL_TABS,
        next_topic_code=next_topic_code
    )

@app.route("/admin/user_action", methods=["POST"])
@roles_required("Admin")
def admin_user_action():
    action = request.form.get("action")
    conn = get_db()

    if action == "add_user":
        ucode = (request.form.get("user_code") or "").strip().upper()
        if not ucode or conn.execute("SELECT 1 FROM users WHERE UPPER(user_code) = ?", (ucode,)).fetchone():
            ucode = get_next_user_code(conn)
        name = request.form.get("name", "").strip()
        dept = request.form.get("department", "Controls").strip()
        if dept not in USER_DEPARTMENTS:
            dept = "Controls"
        role = request.form.get("role", "Technician").strip()
        in_matrix = 1 if request.form.get("in_matrix") == "1" else 0
        pw = request.form.get("password", "1234").strip() or "1234"
        try:
            conn.execute(
                "INSERT INTO users (user_code, name, department, role, in_matrix, status, password_hash) VALUES (?, ?, ?, ?, ?, 'Active', ?)",
                (ucode, name, dept, role, in_matrix, generate_password_hash(pw))
            )
            flash(f"User {name} ({ucode}) created in {dept}.", "success")
        except Exception as e:
            flash(f"Error creating user: {e}", "error")

    elif action == "edit_user":
        uid = int(request.form.get("user_id"))
        new_name = request.form.get("name", "").strip()
        if new_name:
            conn.execute("UPDATE users SET name = ? WHERE id = ?", (new_name, uid))
            if uid == session.get("user_id"):
                session["user_name"] = new_name
            flash(f"User name updated to '{new_name}'.", "success")

    elif action == "change_department":
        uid = int(request.form.get("user_id"))
        new_dept = request.form.get("department", "").strip()
        if new_dept in USER_DEPARTMENTS:
            conn.execute("UPDATE users SET department = ? WHERE id = ?", (new_dept, uid))
            if uid == session.get("user_id"):
                session["department"] = new_dept
            flash(f"User department updated to '{new_dept}'.", "success")

    elif action == "reset_password":
        uid = int(request.form.get("user_id"))
        new_pw = request.form.get("new_password", "1234").strip() or "1234"
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new_pw), uid))
        flash("Password reset successfully.", "success")

    elif action == "change_status":
        uid = int(request.form.get("user_id"))
        new_status = request.form.get("status")
        if new_status == "Permanent Delete":
            conn.execute("DELETE FROM employee_skills WHERE user_id = ?", (uid,))
            conn.execute("DELETE FROM snapshots WHERE user_id = ?", (uid,))
            conn.execute("DELETE FROM audit_trail WHERE user_id = ? OR changed_by = ?", (uid, uid))
            conn.execute("DELETE FROM targets WHERE scope_type = 'user_topic' AND scope_value LIKE ?", (f"{uid}:%",))
            conn.execute("DELETE FROM users WHERE id = ?", (uid,))
            flash("User permanently deleted from database.", "success")
        elif new_status in ("Active", "Inactive"):
            conn.execute("UPDATE users SET status = ? WHERE id = ?", (new_status, uid))
            flash(f"User status updated to '{new_status}'.", "success")

    elif action == "change_role":
        uid = int(request.form.get("user_id"))
        new_role = request.form.get("role")
        conn.execute("UPDATE users SET role = ? WHERE id = ?", (new_role, uid))
        if new_role == "Viewer":
            conn.execute("UPDATE users SET in_matrix = 0 WHERE id = ?", (uid,))
        flash(f"User role updated to '{new_role}'.", "success")

    elif action == "toggle_in_matrix":
        uid = int(request.form.get("user_id"))
        conn.execute("UPDATE users SET in_matrix = CASE WHEN in_matrix = 1 THEN 0 ELSE 1 END WHERE id = ?", (uid,))
        flash("User Skill Matrix visibility updated.", "success")

    conn.commit()
    conn.close()
    return redirect(url_for("admin_panel"))

@app.route("/admin/topic_action", methods=["POST"])
@roles_required("Admin")
def admin_topic_action():
    action = request.form.get("action")
    conn = get_db()
    if action == "add_topic":
        tcode = (request.form.get("topic_code") or "").strip().upper()
        if not tcode or conn.execute("SELECT 1 FROM topics WHERE UPPER(topic_code) = ?", (tcode,)).fetchone():
            tcode = get_next_topic_code(conn)
        name = request.form.get("name", "").strip()
        cat = request.form.get("category", "Common").strip()
        sub = request.form.get("sub_division", "").strip() or "General"
        lvl = request.form.get("level_tier", "Level 1").strip()
        tab_grp = compute_tab_group(cat, lvl)
        try:
            def_tgt = max(0, min(4, int(request.form.get("default_target", 3))))
        except (TypeError, ValueError):
            def_tgt = 3
        try:
            cur = conn.execute(
                "INSERT INTO topics (topic_code, name, category, sub_division, level_tier, tab_group, active) VALUES (?, ?, ?, ?, ?, ?, 1)",
                (tcode, name, cat, sub, lvl, tab_grp)
            )
            conn.execute("INSERT INTO targets (scope_type, topic_id, target_level) VALUES ('default', ?, ?)", (cur.lastrowid, def_tgt))
            flash(f"Topic {tcode} ('{name}') added to {tab_grp} under '{sub}'.", "success")
        except Exception as e:
            flash(f"Error adding topic: {e}", "error")
    elif action == "rename_subdivision":
        old_sub = (request.form.get("old_sub_division") or "").strip()
        new_sub = (request.form.get("new_sub_division") or "").strip()
        if old_sub and new_sub and old_sub != new_sub:
            conn.execute(
                "UPDATE topics SET sub_division = ? WHERE TRIM(COALESCE(sub_division, 'General')) = ?",
                (new_sub, old_sub)
            )
            flash(f"Renamed sub-division '{old_sub}' to '{new_sub}'.", "success")
    elif action == "edit_topic":
        tid = int(request.form.get("topic_id"))
        name = request.form.get("name", "").strip()
        cat = request.form.get("category", "Common").strip()
        sub = request.form.get("sub_division", "").strip() or "General"
        lvl = request.form.get("level_tier", "Level 1").strip()
        tab_grp = compute_tab_group(cat, lvl)
        try:
            def_tgt = max(0, min(4, int(request.form.get("default_target", 3))))
        except (TypeError, ValueError):
            def_tgt = 3
        if name:
            conn.execute("UPDATE topics SET name=?, category=?, sub_division=?, level_tier=?, tab_group=? WHERE id=?",
                         (name, cat, sub, lvl, tab_grp, tid))
            existing_tgt = conn.execute(
                "SELECT id FROM targets WHERE scope_type = 'default' AND topic_id = ?",
                (tid,)
            ).fetchone()
            if existing_tgt:
                conn.execute("UPDATE targets SET target_level = ? WHERE id = ?", (def_tgt, existing_tgt["id"]))
            else:
                conn.execute("INSERT INTO targets (scope_type, topic_id, target_level) VALUES ('default', ?, ?)", (tid, def_tgt))
            flash("Topic updated successfully.", "success")

    elif action == "toggle_topic":
        tid = int(request.form.get("topic_id"))
        conn.execute("UPDATE topics SET active = CASE WHEN active = 1 THEN 0 ELSE 1 END WHERE id = ?", (tid,))
        flash("Topic active status toggled.", "success")
    conn.commit()
    conn.close()
    return redirect(url_for("admin_topics"))

@app.route("/admin/seed_io", methods=["GET", "POST"])
@roles_required("Admin")
def admin_seed_io():
    if request.method == "POST":
        file = request.files.get("seed_file")
        mode = request.form.get("import_mode", "merge")
        if not file or not file.filename.endswith(".csv"):
            flash("Please upload a valid .csv file matching seed_data.csv format.", "error")
            return redirect(url_for("admin_seed_io"))
        try:
            u_cnt, t_cnt = import_seed_csv(file.stream, replace_existing=(mode == "replace"))
            flash(f"Import complete: {u_cnt} users and {t_cnt} topics processed ({mode} mode).", "success")
        except Exception as e:
            flash(f"Import failed: {e}", "error")
        return redirect(url_for("admin_seed_io"))

    return render_template("admin_seed_io.html")

@app.route("/admin/export_seed_csv")
@roles_required("Admin")
def admin_export_seed_csv():
    csv_text = export_seed_csv()
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    return Response(
        csv_text,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=seed_data_export_{stamp}.csv"}
    )

@app.route("/admin/backup_db")
@roles_required("Admin")
def admin_backup_db():
    if not os.path.exists(DB_PATH):
        flash("Database file not found.", "error")
        return redirect(url_for("admin_seed_io"))
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return send_file(DB_PATH, as_attachment=True, download_name=f"training_matrix_backup_{stamp}.db")


@app.route("/technician/<int:user_id>")
@login_required
def technician_profile(user_id):
    role = session.get("role")
    if role == "Technician" and session.get("user_id") != user_id:
        flash("Access denied: you can only view your own profile.", "error")
        return redirect(url_for("dashboard"))

    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not user:
        conn.close()
        flash("User not found.", "error")
        return redirect(url_for("dashboard"))

    snap_rows = conn.execute("""
        SELECT snapshot_label, snapshot_date,
               ROUND(AVG(score), 2) as avg_score,
               ROUND(AVG(MAX(0, target_score - score)), 2) as avg_gap,
               ROUND(100.0 * SUM(CASE WHEN score >= target_score THEN 1 ELSE 0 END) / COUNT(*), 1) as readiness_pct
        FROM snapshots
        WHERE user_id = ?
        GROUP BY snapshot_label, snapshot_date
        ORDER BY snapshot_date ASC
    """, (user_id,)).fetchall()

    topics = conn.execute("SELECT * FROM topics WHERE active = 1 ORDER BY tab_group, sub_division, id").fetchall()
    skills_rows = conn.execute("SELECT topic_id, current_score, last_updated FROM employee_skills WHERE user_id = ?", (user_id,)).fetchall()
    scores_map = {r["topic_id"]: {"score": r["current_score"], "last_updated": r["last_updated"]} for r in skills_rows}
    
    targets = get_effective_targets(conn, [user], topics)

    skill_items = []
    active_gaps = []
    for t in topics:
        sc_data = scores_map.get(t["id"], {"score": 0, "last_updated": "Never"})
        sc = sc_data["score"]
        tg = targets.get((user_id, t["id"]), 3)
        gap = max(0, tg - sc)
        item = {
            "topic_code": t["topic_code"],
            "name": t["name"],
            "tab_group": t["tab_group"],
            "sub_division": t["sub_division"] or "General",
            "score": sc,
            "target": tg,
            "gap": gap,
            "last_updated": sc_data["last_updated"]
        }
        skill_items.append(item)
        if gap > 0:
            active_gaps.append(item)

    recent_audits = conn.execute("""
        SELECT a.*, c.name as changed_by_name, t.name as topic_name, t.topic_code
        FROM audit_trail a
        JOIN users c ON a.changed_by = c.id
        JOIN topics t ON a.topic_id = t.id
        WHERE a.user_id = ?
        ORDER BY a.timestamp DESC LIMIT 15
    """, (user_id,)).fetchall()

    conn.close()
    return render_template(
        "technician_profile.html",
        profile_user=user,
        snapshots=[dict(r) for r in snap_rows],
        skill_items=skill_items,
        active_gaps=active_gaps,
        recent_audits=recent_audits,
        scale=COMPETENCY_SCALE
    )


@app.route("/export-report")
@login_required
def export_report():
    role = session.get("role")
    if role == "Technician":
        flash("Access denied: Management presentation reports are available to Supervisors, Admins, and Viewers.", "error")
        return redirect(url_for("technician_profile", user_id=session["user_id"]))

    conn = get_db()
    users = conn.execute(
        "SELECT * FROM users WHERE status = 'Active' AND in_matrix = 1 ORDER BY department, user_code"
    ).fetchall()
    topics = conn.execute(
        "SELECT * FROM topics WHERE active = 1 ORDER BY tab_group, sub_division, id"
    ).fetchall()
    skills_rows = conn.execute("SELECT user_id, topic_id, current_score FROM employee_skills").fetchall()
    scores = {(r["user_id"], r["topic_id"]): r["current_score"] for r in skills_rows}
    targets = get_effective_targets(conn, users, topics)

    # 1. Organization 5-year / historical trend
    org_snaps = conn.execute("""
        SELECT snapshot_label, snapshot_date,
               ROUND(AVG(score), 2) as avg_score,
               ROUND(100.0 * SUM(CASE WHEN score >= target_score THEN 1 ELSE 0 END) / COUNT(*), 1) as readiness_pct
        FROM snapshots
        GROUP BY snapshot_label, snapshot_date
        ORDER BY snapshot_date ASC
    """).fetchall()

    # 2. Team / Department progress charts & focus gaps
    departments = sorted(list({u["department"] for u in users}))
    team_reports = []
    for dept in departments:
        dept_users = [u for u in users if u["department"] == dept]
        dept_snaps = conn.execute("""
            SELECT s.snapshot_label, s.snapshot_date,
                   ROUND(AVG(s.score), 2) as avg_score,
                   ROUND(100.0 * SUM(CASE WHEN s.score >= s.target_score THEN 1 ELSE 0 END) / COUNT(*), 1) as readiness_pct
            FROM snapshots s
            JOIN users u ON s.user_id = u.id
            WHERE u.department = ? AND u.status = 'Active' AND u.in_matrix = 1
            GROUP BY s.snapshot_label, s.snapshot_date
            ORDER BY s.snapshot_date ASC
        """, (dept,)).fetchall()

        # Relevant topics for this department (Common + dept-specific)
        dept_lower = dept.strip().lower()
        relevant_topics = [
            t for t in topics
            if "common" in t["tab_group"].lower() or dept_lower in t["tab_group"].lower()
        ]

        # Focus topics (highest gap sum in this team)
        focus_topics = []
        total_sc = 0
        total_tg = 0
        met_count = 0
        total_pairs = len(dept_users) * len(relevant_topics)

        for t in relevant_topics:
            t_gap = 0
            below_cnt = 0
            t_sc_sum = 0
            t_tg_sum = 0
            for u in dept_users:
                sc = scores.get((u["id"], t["id"]), 0)
                tg = targets.get((u["id"], t["id"]), 3)
                t_sc_sum += sc
                t_tg_sum += tg
                total_sc += sc
                total_tg += tg
                if sc >= tg:
                    met_count += 1
                else:
                    t_gap += (tg - sc)
                    below_cnt += 1
            if t_gap > 0:
                focus_topics.append({
                    "topic_code": t["topic_code"],
                    "name": t["name"],
                    "tab_group": t["tab_group"],
                    "sub_division": t["sub_division"] or "General",
                    "avg_score": round(t_sc_sum / len(dept_users), 2) if dept_users else 0,
                    "avg_target": round(t_tg_sum / len(dept_users), 2) if dept_users else 3,
                    "gap_sum": t_gap,
                    "below_count": below_cnt
                })

        focus_topics.sort(key=lambda x: (x["gap_sum"], x["below_count"]), reverse=True)
        team_avg_sc = round(total_sc / total_pairs, 2) if total_pairs else 0
        team_readiness = round(100.0 * met_count / total_pairs, 1) if total_pairs else 0

        team_reports.append({
            "department": dept,
            "tech_count": len(dept_users),
            "avg_score": team_avg_sc,
            "readiness_pct": team_readiness,
            "snapshots": [dict(r) for r in dept_snaps],
            "focus_topics": focus_topics[:12]
        })

    # 3. Individual Technician Progress Charts & Summaries
    tech_reports = []
    for u in users:
        u_snaps = conn.execute("""
            SELECT snapshot_label, snapshot_date,
                   ROUND(AVG(score), 2) as avg_score,
                   ROUND(100.0 * SUM(CASE WHEN score >= target_score THEN 1 ELSE 0 END) / COUNT(*), 1) as readiness_pct
            FROM snapshots
            WHERE user_id = ?
            GROUP BY snapshot_label, snapshot_date
            ORDER BY snapshot_date ASC
        """, (u["id"],)).fetchall()

        dept_lower = u["department"].strip().lower()
        u_topics = [
            t for t in topics
            if "common" in t["tab_group"].lower() or dept_lower in t["tab_group"].lower()
        ]
        u_sc_sum = 0
        u_met = 0
        u_gaps = []
        for t in u_topics:
            sc = scores.get((u["id"], t["id"]), 0)
            tg = targets.get((u["id"], t["id"]), 3)
            u_sc_sum += sc
            if sc >= tg:
                u_met += 1
            else:
                u_gaps.append(f"{t['name']} ({sc}/{tg})")

        tech_reports.append({
            "id": u["id"],
            "user_code": u["user_code"],
            "name": u["name"],
            "department": u["department"],
            "role": u["role"],
            "avg_score": round(u_sc_sum / len(u_topics), 2) if u_topics else 0,
            "readiness_pct": round(100.0 * u_met / len(u_topics), 1) if u_topics else 0,
            "gap_count": len(u_gaps),
            "top_gaps": u_gaps[:4],
            "snapshots": [dict(r) for r in u_snaps]
        })

    # 4. Complete Skill Matrix grouped by Tab Group
    matrix_sections = []
    for tab in ALL_TABS:
        tab_topics = [t for t in topics if t["tab_group"] == tab]
        if not tab_topics:
            continue
        if "controls" in tab.lower():
            tab_users = [u for u in users if u["department"].strip().lower() == "controls"]
        elif "mechanical" in tab.lower():
            tab_users = [u for u in users if u["department"].strip().lower() == "mechanical"]
        else:
            tab_users = list(users)

        matrix_sections.append({
            "tab_name": tab,
            "users": tab_users,
            "topics": tab_topics
        })

    # Organization KPIs
    org_avg_score = round(sum(t["avg_score"] for t in tech_reports) / len(tech_reports), 2) if tech_reports else 0
    org_readiness = round(sum(t["readiness_pct"] for t in tech_reports) / len(tech_reports), 1) if tech_reports else 0

    conn.close()
    return render_template(
        "export_report.html",
        generated_at=datetime.now().strftime("%B %d, %Y at %I:%M %p"),
        org_avg_score=org_avg_score,
        org_readiness=org_readiness,
        total_techs=len(users),
        total_topics=len(topics),
        org_snapshots=[dict(r) for r in org_snaps],
        team_reports=team_reports,
        tech_reports=tech_reports,
        matrix_sections=matrix_sections,
        scores=scores,
        targets=targets,
        scale=COMPETENCY_SCALE
    )

if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=5000, debug=False)

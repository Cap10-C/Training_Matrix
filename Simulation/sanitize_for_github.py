import os
import sqlite3

DB_PATH = os.environ.get("TM_DB_PATH", "training_matrix.db")

def sanitize_db():
    if not os.path.exists(DB_PATH):
        print(f"Database '{DB_PATH}' not found.")
        return {}

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    topics = cur.execute("SELECT id, name, sub_division FROM topics ORDER BY id").fetchall()

    # Map each unique existing sub_division (in order) to Subdivision 1..N
    subdiv_map = {}
    for t in topics:
        raw_sd = (t["sub_division"] or "").strip() or "General"
        if raw_sd not in subdiv_map:
            subdiv_map[raw_sd] = f"Subdivision {len(subdiv_map) + 1}"

    # Rename topics to Topic 1..N and map sub_division
    topic_name_map = {}
    for idx, t in enumerate(topics, start=1):
        new_name = f"Topic {idx}"
        raw_sd = (t["sub_division"] or "").strip() or "General"
        new_sd = subdiv_map[raw_sd]
        topic_name_map[t["name"]] = new_name

        cur.execute(
            "UPDATE topics SET name = ?, sub_division = ? WHERE id = ?",
            (new_name, new_sd, t["id"]),
        )

    conn.commit()
    conn.close()

    print(f"Renamed {len(topics)} topics to 'Topic 1'..'Topic {len(topics)}'.")
    print(f"Renamed {len(subdiv_map)} sub-divisions to 'Subdivision 1'..'Subdivision {len(subdiv_map)}'.")
    return topic_name_map, subdiv_map

if __name__ == "__main__":
    t_map, s_map = sanitize_db()

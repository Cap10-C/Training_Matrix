import csv
import os
import sqlite3

DB_PATH = os.environ.get("TM_DB_PATH", "training_matrix.db")
SEED_CSV_PATH = "seed_data.csv"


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


def sanitize_seed_csv(topic_name_map, subdiv_map):
    if not os.path.exists(SEED_CSV_PATH):
        return

    with open(SEED_CSV_PATH, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames
        rows = list(reader)

    if not fieldnames:
        return

    for row in rows:
        if "name" in row and row["name"] in topic_name_map:
            row["name"] = topic_name_map[row["name"]]
        if "sub_division" in row:
            raw_sd = (row["sub_division"] or "").strip() or "General"
            if raw_sd in subdiv_map:
                row["sub_division"] = subdiv_map[raw_sd]

    with open(SEED_CSV_PATH, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Sanitized '{SEED_CSV_PATH}'.")


if __name__ == "__main__":
    t_map, s_map = sanitize_db()
    if t_map or s_map:
        sanitize_seed_csv(t_map, s_map)
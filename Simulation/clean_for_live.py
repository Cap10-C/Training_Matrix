import sqlite3
import os

DB_PATH = os.environ.get("TM_DB_PATH", "training_matrix.db")

def clean_for_production():
    if not os.path.exists(DB_PATH):
        print(f"Error: '{DB_PATH}' not found!")
        return

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    print("Cleaning simulation data for go-live...")

    # 1. Wipe all employee skill scores back to 0 (No Exposure)
    cur.execute("DELETE FROM employee_skills")

    # 2. Wipe historical 5-year trend snapshots
    cur.execute("DELETE FROM snapshots")

    # 3. Wipe all simulation audit trail history
    cur.execute("DELETE FROM audit_trail")

    conn.commit()
    conn.close()

    print("Success! All scores, snapshots, and audit logs have been wiped clean.")
    print("Your users, topics, and target settings are fully preserved and ready for live use.")

if __name__ == "__main__":
    clean_for_production()
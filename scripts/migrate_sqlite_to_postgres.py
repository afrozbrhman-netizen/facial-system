"""
One-shot migration helper to copy local SQLite data (attendance.db) into PostgreSQL.
Usage:
    pip install -r requirements-postgres.txt
    set DATABASE_URL=postgresql://user:pass@host:5432/dbname
    python scripts/migrate_sqlite_to_postgres.py
"""
import os
import sqlite3
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SQLITE_PATH = os.path.join(BASE_DIR, "attendance.db")
SCHEMA_PATH = os.path.join(BASE_DIR, "backend", "models", "postgres_schema.sql")

TABLES_IN_ORDER = [
    "departments",
    "employees",
    "users",
    "students",
    "attendance",
    "face_embeddings",
    "attendance_rules",
    "leaves",
    "holidays",
    "timetable",
    "audit_logs",
    "notifications",
    "email_config",
]


def main():
    db_url = os.environ.get("DATABASE_URL", "").strip()
    if db_url.startswith("postgres://"):
        db_url = db_url.replace("postgres://", "postgresql://", 1)
    if not db_url:
        print("Error: set DATABASE_URL environment variable to your PostgreSQL connection string.")
        sys.exit(1)

    try:
        import psycopg2
    except ImportError:
        print("Error: psycopg2 not installed. Run: pip install -r requirements-postgres.txt")
        sys.exit(1)

    sq_conn = sqlite3.connect(SQLITE_PATH)
    sq_conn.row_factory = sqlite3.Row
    pg_conn = psycopg2.connect(db_url)

    try:
        with pg_conn.cursor() as pg_cur:
            with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
                pg_cur.execute(f.read())

            for table in TABLES_IN_ORDER:
                sq_cur = sq_conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)
                )
                if not sq_cur.fetchone():
                    continue
                rows = sq_conn.execute(f"SELECT * FROM {table}").fetchall()
                if not rows:
                    print(f"Skipping empty table: {table}")
                    continue
                cols = list(rows[0].keys())
                col_list = ", ".join(cols)
                placeholders = ", ".join(["%s"] * len(cols))
                sql = f"INSERT INTO {table} ({col_list}) VALUES ({placeholders}) ON CONFLICT DO NOTHING"
                for r in rows:
                    pg_cur.execute(sql, tuple(r[c] for c in cols))
                print(f"Migrated {len(rows)} row(s) -> {table}")

        pg_conn.commit()
        print("Migration complete!")
    finally:
        sq_conn.close()
        pg_conn.close()


if __name__ == "__main__":
    main()

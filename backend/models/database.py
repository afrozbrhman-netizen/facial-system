import os
import re
import sqlite3
import threading
import datetime
from backend.core.config import Config
from backend.core.security import hash_password


class _CompatRow(dict):
    """Row wrapper supporting both dict key access (row['col']) and positional index access (row[0]) like sqlite3.Row."""

    def __init__(self, columns: list, values: tuple):
        super().__init__(zip(columns, values))
        self._values = tuple(values)

    def __getitem__(self, key):
        if isinstance(key, (int, slice)):
            return self._values[key]
        return super().__getitem__(key)


def _replace_qmarks_outside_quotes(sql: str) -> str:
    """Replaces SQLite '?' parameter placeholders with PostgreSQL '%s', skipping string literals."""
    out = []
    in_single = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_single and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single = not in_single
        elif ch == "?" and not in_single:
            out.append("%s")
        elif ch == "%" and not in_single:
            out.append("%%")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _translate_sql_for_postgres(sql: str) -> tuple[str, bool]:
    """
    Translates common SQLite query patterns to PostgreSQL.
    Returns (translated_sql, needs_returning_id).
    """
    s = sql.strip().rstrip(";")
    needs_returning = False

    # Replace COLLATE NOCASE equality if any slips through
    s = re.sub(
        r"(\b[\w.]+\b)\s*=\s*\?\s+COLLATE\s+NOCASE",
        r"LOWER(\1) = LOWER(?)",
        s,
        flags=re.IGNORECASE,
    )

    # Translate INSERT OR IGNORE INTO ... -> INSERT INTO ... ON CONFLICT DO NOTHING
    if re.match(r"^INSERT\s+OR\s+IGNORE\s+INTO\b", s, flags=re.IGNORECASE):
        s = re.sub(r"^INSERT\s+OR\s+IGNORE\s+INTO\b", "INSERT INTO", s, flags=re.IGNORECASE)
        if "ON CONFLICT" not in s.upper():
            s = f"{s} ON CONFLICT DO NOTHING"

    # Translate '?' placeholders to '%s' outside string literals
    s = _replace_qmarks_outside_quotes(s)

    # Add RETURNING <pk> for simple INSERTs so cursor.lastrowid works transparently
    m_ins = re.match(r"^INSERT\s+INTO\s+([a-zA-Z_][\w]*)\b", s, flags=re.IGNORECASE)
    has_do_nothing = bool(re.search(r"ON\s+CONFLICT\b.*DO\s+NOTHING", s, flags=re.IGNORECASE | re.DOTALL))
    if m_ins and "RETURNING" not in s.upper() and not has_do_nothing:
        tbl = m_ins.group(1).lower()
        if tbl == "students":
            s = f"{s} RETURNING serial_no"
            needs_returning = True
        elif tbl not in ("email_config", "sms_config"):
            s = f"{s} RETURNING id"
            needs_returning = True

    return s, needs_returning


class _PostgresCursor:
    """psycopg2 cursor wrapper providing sqlite3-compatible row access and lastrowid."""

    def __init__(self, raw_cursor):
        self._cur = raw_cursor
        self.lastrowid = None

    @property
    def rowcount(self):
        return self._cur.rowcount

    def execute(self, sql: str, params=()):
        translated, needs_ret = _translate_sql_for_postgres(sql)
        if params:
            self._cur.execute(translated, tuple(params))
        else:
            self._cur.execute(translated)
        if needs_ret:
            row = self._cur.fetchone()
            self.lastrowid = row[0] if row else None
        else:
            self.lastrowid = None
        return self

    def _wrap(self, row):
        if row is None:
            return None
        cols = [desc[0] for desc in (self._cur.description or [])]
        return _CompatRow(cols, row)

    def fetchone(self):
        return self._wrap(self._cur.fetchone())

    def fetchall(self):
        rows = self._cur.fetchall()
        cols = [desc[0] for desc in (self._cur.description or [])]
        return [_CompatRow(cols, r) for r in rows]


class _PostgresConnection:
    """psycopg2 connection wrapper with clean commit/rollback/close context-manager lifecycle."""

    def __init__(self, raw_conn):
        self._conn = raw_conn

    def cursor(self):
        return _PostgresCursor(self._conn.cursor())

    def execute(self, sql: str, params=()):
        cur = self.cursor()
        cur.execute(sql, params)
        return cur

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        try:
            if exc_type is None:
                self._conn.commit()
            else:
                self._conn.rollback()
        finally:
            self._conn.close()
        return False


class Database:
    """Thread-safe dual-backend database manager (PostgreSQL via DATABASE_URL, SQLite default)."""

    def __init__(self, db_path=Config.DB_PATH, database_url=None):
        self.db_path = db_path
        url = (database_url if database_url is not None else Config.DATABASE_URL) or ""
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql://", 1)
        # Allow explicit SQLite test paths to stay on SQLite even if DATABASE_URL is set in env
        if database_url is None and db_path != Config.DB_PATH:
            url = ""
        self.database_url = url.strip()
        self.backend = "postgresql" if self.database_url.startswith("postgresql://") else "sqlite"
        self.lock = threading.Lock()
        self.init_db()

    def get_connection(self):
        if self.backend == "postgresql":
            import psycopg2
            raw_conn = psycopg2.connect(self.database_url)
            return _PostgresConnection(raw_conn)
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _seed_defaults(self, cur):
        """Seeds default departments, rules, and initial accounts idempotently across both DB backends."""
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # Seed initial departments if empty
        cur.execute("SELECT COUNT(*) FROM departments")
        if cur.fetchone()[0] == 0:
            depts = [
                ("Computer Science", "CS"),
                ("Information Technology", "IT"),
                ("Electronics & Comm.", "ECE"),
                ("Human Resources", "HR"),
                ("Administration", "ADMIN"),
            ]
            for d_name, d_code in depts:
                cur.execute(
                    "INSERT INTO departments (name, code, created_at) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                    (d_name, d_code, now),
                )

        # Seed initial attendance rules if empty
        cur.execute("SELECT COUNT(*) FROM attendance_rules")
        if cur.fetchone()[0] == 0:
            cur.execute(
                """
                INSERT INTO attendance_rules
                (rule_name, work_start_time, late_threshold_time, work_end_time, min_attendance_percent, is_active, updated_at)
                VALUES ('Default Standard Policy', '09:00 AM', '09:15 AM', '05:00 PM', 75.0, 1, ?)
                """,
                (now,),
            )

        # Ensure EMP001 demo profile exists before linking foreign key (important on fresh PostgreSQL DB)
        cur.execute(
            """
            INSERT INTO employees (employee_code, full_name, email, department_id, designation_class, joining_date, status, created_at)
            VALUES ('EMP001', 'Demo Student', 'emp001@attendance.studio',
                    (SELECT id FROM departments WHERE code = 'CS' LIMIT 1), 'Enrolled Student', ?, 'active', ?)
            ON CONFLICT(employee_code) DO NOTHING
            """,
            (now, now),
        )
        cur.execute("SELECT id FROM employees WHERE employee_code = 'EMP001' LIMIT 1")
        emp001_row = cur.fetchone()
        emp001_id = emp001_row[0] if emp001_row else None

        # Seed initial administrative, faculty, and demo student accounts
        users_to_seed = [
            ("admin", "admin@attendance.studio", "Admin@123", "admin", None),
            ("teacher", "teacher@attendance.studio", "Teacher@123", "teacher_hr", None),
            ("misba", "misba@attendance.studio", "Misba@123", "teacher_hr", None),
            ("EMP001", "emp001@attendance.studio", "Student@123", "student_employee", emp001_id),
        ]
        for u, email, pwd, role, eid in users_to_seed:
            pwd_h = hash_password(pwd)
            cur.execute(
                """
                INSERT INTO users (username, email, password_hash, role, employee_id, status, created_at)
                VALUES (?, ?, ?, ?, ?, 'active', ?)
                ON CONFLICT DO NOTHING
                """,
                (u, email, pwd_h, role, eid, now),
            )

        # Auto-sync existing 'students' table to 'employees' & 'users'
        cur.execute("SELECT serial_no, student_id, name, registered_at FROM students")
        existing_students = cur.fetchall()
        for s in existing_students:
            sid_str = str(s["student_id"])
            sname = str(s["name"])
            reg_at = s["registered_at"] or now
            cur.execute(
                """
                INSERT INTO employees (employee_code, full_name, email, department_id, designation_class, joining_date, created_at)
                VALUES (?, ?, ?, (SELECT id FROM departments ORDER BY id ASC LIMIT 1), 'Enrolled Student', ?, ?)
                ON CONFLICT(employee_code) DO NOTHING
                """,
                (sid_str, sname, f"{sid_str}@student.local", reg_at, reg_at),
            )
            pwd_h = hash_password(f"{sid_str}@123")
            cur.execute(
                """
                INSERT INTO users (username, email, password_hash, role, employee_id, status, created_at)
                VALUES (?, ?, ?, 'student_employee', (SELECT id FROM employees WHERE employee_code = ?), 'active', ?)
                ON CONFLICT(username) DO NOTHING
                """,
                (sid_str, f"{sid_str}@student.local", pwd_h, sid_str, reg_at),
            )

    def init_db(self):
        with self.lock:
            if self.backend == "postgresql":
                schema_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "postgres_schema.sql")
                with open(schema_path, "r", encoding="utf-8") as f:
                    schema_sql = f.read()
                with self.get_connection() as conn:
                    cur = conn.cursor()
                    cur._cur.execute(schema_sql)
                    # Safe incremental column migrations for existing PostgreSQL databases (e.g. Neon)
                    cur._cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version INTEGER DEFAULT 1")
                    cur._cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS staff_role TEXT")
                    cur._cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS full_name TEXT")
                    self._seed_defaults(cur)
                    conn.commit()
                return

            with self.get_connection() as conn:
                cur = conn.cursor()

                # 1. Users table (Role-Based Access Control)
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS users (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        username TEXT UNIQUE NOT NULL,
                        email TEXT UNIQUE,
                        phone TEXT,
                        password_hash TEXT NOT NULL,
                        role TEXT NOT NULL CHECK(role IN ('admin', 'teacher_hr', 'student_employee')),
                        staff_role TEXT,
                        full_name TEXT,
                        employee_id INTEGER,
                        status TEXT DEFAULT 'active',
                        token_version INTEGER DEFAULT 1,
                        created_at TEXT NOT NULL,
                        last_login TEXT
                    )
                ''')

                # 2. Departments table
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS departments (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT UNIQUE NOT NULL,
                        code TEXT UNIQUE,
                        created_at TEXT NOT NULL
                    )
                ''')

                # 3. Employees / Students Profile table
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS employees (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        employee_code TEXT UNIQUE NOT NULL,
                        full_name TEXT NOT NULL,
                        email TEXT,
                        phone TEXT,
                        department_id INTEGER,
                        designation_class TEXT DEFAULT 'Student',
                        joining_date TEXT,
                        profile_photo_path TEXT,
                        status TEXT DEFAULT 'active',
                        token_version INTEGER DEFAULT 1,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY (department_id) REFERENCES departments(id) ON DELETE SET NULL
                    )
                ''')

                # 4. Face Biometric Embeddings (128-d vector storage)
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS face_embeddings (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        employee_id INTEGER NOT NULL,
                        embedding_json TEXT NOT NULL,
                        photo_path TEXT,
                        quality_score REAL DEFAULT 1.0,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
                    )
                ''')

                # 5. Configurable Attendance Rules & Thresholds
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS attendance_rules (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        rule_name TEXT DEFAULT 'Standard Shift',
                        work_start_time TEXT DEFAULT '09:00 AM',
                        late_threshold_time TEXT DEFAULT '09:15 AM',
                        work_end_time TEXT DEFAULT '05:00 PM',
                        min_attendance_percent REAL DEFAULT 75.0,
                        is_active INTEGER DEFAULT 1,
                        updated_at TEXT NOT NULL
                    )
                ''')

                # 6. Leave Records
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS leaves (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        employee_id INTEGER NOT NULL,
                        start_date TEXT NOT NULL,
                        end_date TEXT NOT NULL,
                        leave_type TEXT DEFAULT 'Casual',
                        reason TEXT,
                        status TEXT DEFAULT 'Approved' CHECK(status IN ('Pending', 'Approved', 'Rejected')),
                        approved_by TEXT,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
                    )
                ''')

                # 7. Holidays
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS holidays (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        holiday_date TEXT UNIQUE NOT NULL,
                        name TEXT NOT NULL,
                        description TEXT
                    )
                ''')

                # 8. Audit Activity Logs
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS audit_logs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER,
                        username TEXT,
                        action TEXT NOT NULL,
                        entity_type TEXT,
                        entity_id TEXT,
                        details TEXT,
                        ip_address TEXT,
                        timestamp TEXT NOT NULL
                    )
                ''')

                # 9. System Notifications
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS notifications (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER,
                        title TEXT NOT NULL,
                        message TEXT NOT NULL,
                        type TEXT DEFAULT 'info' CHECK(type IN ('info', 'warning', 'success', 'danger')),
                        is_read INTEGER DEFAULT 0,
                        created_at TEXT NOT NULL
                    )
                ''')

                # 10. OTP Challenges (Login 2FA & Forgot Password Verification)
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS otp_challenges (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        challenge_id TEXT UNIQUE NOT NULL,
                        user_id INTEGER NOT NULL,
                        purpose TEXT NOT NULL CHECK(purpose IN ('login', 'password_reset')),
                        otp_salt TEXT NOT NULL,
                        otp_hash TEXT NOT NULL,
                        attempts INTEGER DEFAULT 0,
                        max_attempts INTEGER DEFAULT 5,
                        verified INTEGER DEFAULT 0,
                        used INTEGER DEFAULT 0,
                        expires_at INTEGER NOT NULL,
                        last_sent_at INTEGER NOT NULL,
                        ip_address TEXT,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                    )
                ''')

                # 11. Persisted SMTP Email Configuration (single row)
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS email_config (
                        id INTEGER PRIMARY KEY CHECK(id = 1),
                        smtp_host TEXT DEFAULT '',
                        smtp_port INTEGER DEFAULT 587,
                        smtp_user TEXT DEFAULT '',
                        smtp_password TEXT DEFAULT '',
                        smtp_from TEXT DEFAULT '',
                        use_tls INTEGER DEFAULT 1,
                        enabled INTEGER DEFAULT 0,
                        updated_at TEXT NOT NULL
                    )
                ''')

                # 11b. Persisted SMS Gateway Configuration (Twilio, single row)
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS sms_config (
                        id INTEGER PRIMARY KEY CHECK(id = 1),
                        provider TEXT DEFAULT 'twilio',
                        account_sid TEXT DEFAULT '',
                        auth_token TEXT DEFAULT '',
                        from_number TEXT DEFAULT '',
                        enabled INTEGER DEFAULT 0,
                        updated_at TEXT NOT NULL
                    )
                ''')

                # 12. Weekly Class Timetable / Shift Schedule (for Subject Auto-Select)
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS timetable (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        day_of_week INTEGER NOT NULL CHECK(day_of_week BETWEEN 0 AND 6),
                        start_time TEXT NOT NULL,
                        end_time TEXT NOT NULL,
                        subject TEXT NOT NULL,
                        category TEXT DEFAULT 'Classroom Lecture',
                        department_id INTEGER,
                        room TEXT DEFAULT '',
                        created_at TEXT NOT NULL,
                        FOREIGN KEY (department_id) REFERENCES departments(id) ON DELETE SET NULL
                    )
                ''')

                # 12b. Parent Absent Alert Delivery Logs (duplicate prevention & audit history)
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS parent_alert_logs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        employee_id INTEGER NOT NULL,
                        student_code TEXT NOT NULL,
                        student_name TEXT NOT NULL,
                        alert_date TEXT NOT NULL,
                        parent_name TEXT,
                        parent_phone TEXT,
                        parent_email TEXT,
                        channel TEXT NOT NULL,
                        status TEXT NOT NULL,
                        message TEXT NOT NULL,
                        details TEXT,
                        triggered_by TEXT,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
                    )
                ''')

                # Ensure employees table has parent/guardian contact columns
                cur.execute("PRAGMA table_info(employees)")
                emp_cols = [c[1] for c in cur.fetchall()]
                if 'parent_name' not in emp_cols:
                    cur.execute("ALTER TABLE employees ADD COLUMN parent_name TEXT")
                if 'parent_phone' not in emp_cols:
                    cur.execute("ALTER TABLE employees ADD COLUMN parent_phone TEXT")
                if 'parent_email' not in emp_cols:
                    cur.execute("ALTER TABLE employees ADD COLUMN parent_email TEXT")

                # Ensure users table has phone column & backfill from employees
                cur.execute("PRAGMA table_info(users)")
                user_cols = [c[1] for c in cur.fetchall()]
                if 'phone' not in user_cols:
                    cur.execute("ALTER TABLE users ADD COLUMN phone TEXT")
                if 'token_version' not in user_cols:
                    cur.execute("ALTER TABLE users ADD COLUMN token_version INTEGER DEFAULT 1")
                if 'staff_role' not in user_cols:
                    cur.execute("ALTER TABLE users ADD COLUMN staff_role TEXT")
                if 'full_name' not in user_cols:
                    cur.execute("ALTER TABLE users ADD COLUMN full_name TEXT")
                cur.execute("""
                    UPDATE users
                    SET phone = (SELECT e.phone FROM employees e WHERE e.id = users.employee_id)
                    WHERE (phone IS NULL OR phone = '') AND employee_id IS NOT NULL
                """)

                # Ensure otp_challenges table tracks delivery channel
                cur.execute("PRAGMA table_info(otp_challenges)")
                otp_cols = [c[1] for c in cur.fetchall()]
                if 'channel' not in otp_cols:
                    cur.execute("ALTER TABLE otp_challenges ADD COLUMN channel TEXT DEFAULT 'email'")

                # Ensure attendance_rules table has geofencing columns
                cur.execute("PRAGMA table_info(attendance_rules)")
                rule_cols = [c[1] for c in cur.fetchall()]
                if 'geofence_enabled' not in rule_cols:
                    cur.execute("ALTER TABLE attendance_rules ADD COLUMN geofence_enabled INTEGER DEFAULT 0")
                if 'geofence_lat' not in rule_cols:
                    cur.execute("ALTER TABLE attendance_rules ADD COLUMN geofence_lat REAL")
                if 'geofence_lng' not in rule_cols:
                    cur.execute("ALTER TABLE attendance_rules ADD COLUMN geofence_lng REAL")
                if 'geofence_radius_meters' not in rule_cols:
                    cur.execute("ALTER TABLE attendance_rules ADD COLUMN geofence_radius_meters INTEGER DEFAULT 200")

                # Ensure attendance table has check_in_time, check_out_time, duration_minutes
                cur.execute("PRAGMA table_info(attendance)")
                att_cols = [c[1] for c in cur.fetchall()]
                if 'check_in_time' not in att_cols:
                    cur.execute("ALTER TABLE attendance ADD COLUMN check_in_time TEXT")
                if 'check_out_time' not in att_cols:
                    cur.execute("ALTER TABLE attendance ADD COLUMN check_out_time TEXT")
                if 'duration_minutes' not in att_cols:
                    cur.execute("ALTER TABLE attendance ADD COLUMN duration_minutes INTEGER DEFAULT 0")
                if 'confidence_score' not in att_cols:
                    cur.execute("ALTER TABLE attendance ADD COLUMN confidence_score REAL DEFAULT 0.0")
                if 'verified_by' not in att_cols:
                    cur.execute("ALTER TABLE attendance ADD COLUMN verified_by TEXT DEFAULT 'face'")

                # Create indexes for high-throughput queries
                cur.execute("CREATE INDEX IF NOT EXISTS idx_att_date ON attendance(date);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_att_student ON attendance(student_id);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_emp_code ON employees(employee_code);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_logs(timestamp);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_otp_challenge ON otp_challenges(challenge_id);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_otp_user_purpose ON otp_challenges(user_id, purpose);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_leaves_emp_status ON leaves(employee_id, status);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_holidays_date ON holidays(holiday_date);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_timetable_day ON timetable(day_of_week);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_users_phone ON users(phone);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_parent_alerts_date ON parent_alert_logs(alert_date, student_code);")

                # Seed default departments, rules, accounts & sync legacy students
                self._seed_defaults(cur)
                conn.commit()

# Global database instance
db = Database()

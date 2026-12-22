-- PostgreSQL Schema for Attendance Studio 2.0 (Cloud / Render Postgres / Supabase)
-- Run this against your provisioned PostgreSQL database before running scripts/migrate_sqlite_to_postgres.py

CREATE TABLE IF NOT EXISTS departments (
    id SERIAL PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    code TEXT UNIQUE,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS employees (
    id SERIAL PRIMARY KEY,
    employee_code TEXT UNIQUE NOT NULL,
    full_name TEXT NOT NULL,
    email TEXT,
    phone TEXT,
    department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL,
    designation_class TEXT DEFAULT 'Student',
    joining_date TEXT,
    profile_photo_path TEXT,
    parent_name TEXT,
    parent_phone TEXT,
    parent_email TEXT,
    status TEXT DEFAULT 'active',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    email TEXT UNIQUE,
    phone TEXT,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('admin', 'teacher_hr', 'student_employee')),
    staff_role TEXT,
    full_name TEXT,
    employee_id INTEGER REFERENCES employees(id) ON DELETE SET NULL,
    status TEXT DEFAULT 'active',
    token_version INTEGER DEFAULT 1,
    created_at TEXT NOT NULL,
    last_login TEXT
);

CREATE TABLE IF NOT EXISTS students (
    serial_no SERIAL PRIMARY KEY,
    student_id TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    image_count INTEGER DEFAULT 0,
    registered_at TEXT
);

CREATE TABLE IF NOT EXISTS attendance (
    id SERIAL PRIMARY KEY,
    student_id TEXT NOT NULL,
    name TEXT,
    date TEXT NOT NULL,
    time TEXT,
    status TEXT DEFAULT 'Present',
    created_at TEXT,
    log_type TEXT,
    category TEXT,
    subject TEXT,
    shift_status TEXT,
    check_in_time TEXT,
    check_out_time TEXT,
    duration_minutes INTEGER DEFAULT 0,
    confidence_score DOUBLE PRECISION DEFAULT 0.0,
    verified_by TEXT DEFAULT 'face'
);

CREATE TABLE IF NOT EXISTS face_embeddings (
    id SERIAL PRIMARY KEY,
    employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    embedding_json TEXT NOT NULL,
    photo_path TEXT,
    quality_score DOUBLE PRECISION DEFAULT 1.0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS attendance_rules (
    id SERIAL PRIMARY KEY,
    rule_name TEXT DEFAULT 'Standard Shift',
    work_start_time TEXT DEFAULT '09:00 AM',
    late_threshold_time TEXT DEFAULT '09:15 AM',
    work_end_time TEXT DEFAULT '05:00 PM',
    min_attendance_percent DOUBLE PRECISION DEFAULT 75.0,
    geofence_enabled INTEGER DEFAULT 0,
    geofence_lat DOUBLE PRECISION,
    geofence_lng DOUBLE PRECISION,
    geofence_radius_meters INTEGER DEFAULT 200,
    is_active INTEGER DEFAULT 1,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS leaves (
    id SERIAL PRIMARY KEY,
    employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    leave_type TEXT DEFAULT 'Casual',
    reason TEXT,
    status TEXT DEFAULT 'Pending' CHECK(status IN ('Pending', 'Approved', 'Rejected')),
    approved_by TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS holidays (
    id SERIAL PRIMARY KEY,
    holiday_date TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    description TEXT
);

CREATE TABLE IF NOT EXISTS timetable (
    id SERIAL PRIMARY KEY,
    day_of_week INTEGER NOT NULL CHECK(day_of_week BETWEEN 0 AND 6),
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    subject TEXT NOT NULL,
    category TEXT DEFAULT 'Classroom Lecture',
    department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL,
    room TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id SERIAL PRIMARY KEY,
    user_id INTEGER,
    username TEXT,
    action TEXT NOT NULL,
    entity_type TEXT,
    entity_id TEXT,
    details TEXT,
    ip_address TEXT,
    timestamp TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id SERIAL PRIMARY KEY,
    user_id INTEGER,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    type TEXT DEFAULT 'info' CHECK(type IN ('info', 'warning', 'success', 'danger')),
    is_read INTEGER DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS otp_challenges (
    id SERIAL PRIMARY KEY,
    challenge_id TEXT UNIQUE NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    purpose TEXT NOT NULL CHECK(purpose IN ('login', 'password_reset')),
    channel TEXT DEFAULT 'email',
    otp_salt TEXT NOT NULL,
    otp_hash TEXT NOT NULL,
    attempts INTEGER DEFAULT 0,
    max_attempts INTEGER DEFAULT 5,
    verified INTEGER DEFAULT 0,
    used INTEGER DEFAULT 0,
    expires_at BIGINT NOT NULL,
    last_sent_at BIGINT NOT NULL,
    ip_address TEXT,
    created_at TEXT NOT NULL
);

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
);

CREATE TABLE IF NOT EXISTS sms_config (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    provider TEXT DEFAULT 'twilio',
    account_sid TEXT DEFAULT '',
    auth_token TEXT DEFAULT '',
    from_number TEXT DEFAULT '',
    enabled INTEGER DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS parent_alert_logs (
    id SERIAL PRIMARY KEY,
    employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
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
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_users_phone ON users(phone);
CREATE INDEX IF NOT EXISTS idx_parent_alerts_date ON parent_alert_logs(alert_date, student_code);

CREATE INDEX IF NOT EXISTS idx_att_date ON attendance(date);
CREATE INDEX IF NOT EXISTS idx_att_student ON attendance(student_id);
CREATE INDEX IF NOT EXISTS idx_emp_code ON employees(employee_code);
CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_logs(timestamp);
CREATE INDEX IF NOT EXISTS idx_otp_challenge ON otp_challenges(challenge_id);
CREATE INDEX IF NOT EXISTS idx_leaves_emp_status ON leaves(employee_id, status);
CREATE INDEX IF NOT EXISTS idx_holidays_date ON holidays(holiday_date);
CREATE INDEX IF NOT EXISTS idx_timetable_day ON timetable(day_of_week);

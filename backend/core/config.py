import os
import secrets

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "enterprise_attendance_studio_secret_2026_x7k9")
    JWT_SECRET = os.environ.get("JWT_SECRET", "enterprise_attendance_studio_jwt_token_2026_m4p2")
    JWT_EXPIRATION_HOURS = int(os.environ.get("JWT_EXPIRATION_HOURS", 24))
    REMEMBER_ME_DAYS_USER = int(os.environ.get("REMEMBER_ME_DAYS_USER", 30))
    REMEMBER_ME_DAYS_ADMIN = int(os.environ.get("REMEMBER_ME_DAYS_ADMIN", 7))
    
    # Database (SQLite default; set DATABASE_URL for PostgreSQL readiness)
    DB_PATH = os.path.join(BASE_DIR, "attendance.db")
    DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
    if DATABASE_URL.startswith("postgres://"):
        DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)
    DB_BACKEND = "postgresql" if DATABASE_URL.startswith("postgresql://") else "sqlite"

    # Production Auth Hardening
    # Set ALLOW_DEFAULT_STUDENT_PASSWORD=false in production to disable Student@123 / <ID>@123 fallback
    ALLOW_DEFAULT_STUDENT_PASSWORD = os.environ.get("ALLOW_DEFAULT_STUDENT_PASSWORD", "true").strip().lower() in ("1", "true", "yes")
    LOW_ATTENDANCE_ALERT_THRESHOLD = float(os.environ.get("LOW_ATTENDANCE_ALERT_THRESHOLD", 75.0))
    
    # Biometric directories
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
    TRAINING_IMAGE_DIR = os.path.join(BASE_DIR, "TrainingImage")
    TRAINER_FILE = os.path.join(BASE_DIR, "TrainingImageLabel", "Trainer.yml")
    HAARCASCADE_FILE = os.path.join(BASE_DIR, "haarcascade_frontalface_default.xml")
    
    # Reports & Exports
    EXCEL_ATTENDANCE_FILE = os.path.join(BASE_DIR, "Attendance", "Attendance.xlsx")
    EXCEL_STUDENT_FILE = os.path.join(BASE_DIR, "StudentDetails", "StudentDetails.xlsx")
    
    # Recognition tolerances
    FACE_MATCH_TOLERANCE = float(os.environ.get("FACE_MATCH_TOLERANCE", 0.52))  # dlib distance: lower = stricter
    LIVENESS_EAR_THRESHOLD = float(os.environ.get("LIVENESS_EAR_THRESHOLD", 0.22)) # Eye Aspect Ratio for blink
    LIVENESS_BLUR_THRESHOLD = float(os.environ.get("LIVENESS_BLUR_THRESHOLD", 60.0)) # Laplacian variance

    # OTP & SMTP Email Configuration (supports both SMTP_* and Flask-Mail MAIL_* env var names)
    OTP_EXPIRY_MINUTES = int(os.environ.get("OTP_EXPIRY_MINUTES", 5))
    OTP_MAX_ATTEMPTS = int(os.environ.get("OTP_MAX_ATTEMPTS", 5))
    OTP_RESEND_COOLDOWN_SECONDS = int(os.environ.get("OTP_RESEND_COOLDOWN_SECONDS", 30))
    SMTP_USER = (os.environ.get("SMTP_USER") or os.environ.get("MAIL_USERNAME") or "").strip()
    SMTP_PASSWORD = (os.environ.get("SMTP_PASSWORD") or os.environ.get("MAIL_PASSWORD") or "").strip()
    _raw_smtp_host = (os.environ.get("SMTP_HOST") or os.environ.get("MAIL_SERVER") or "").strip()
    SMTP_HOST = _raw_smtp_host or ("smtp.gmail.com" if SMTP_USER.lower().endswith("@gmail.com") else "")
    SMTP_PORT = int(os.environ.get("SMTP_PORT") or os.environ.get("MAIL_PORT") or 587)
    SMTP_FROM = (
        os.environ.get("SMTP_FROM")
        or os.environ.get("MAIL_DEFAULT_SENDER")
        or SMTP_USER
        or ""
    ).strip()
    SMTP_USE_TLS = (os.environ.get("SMTP_USE_TLS") or os.environ.get("MAIL_USE_TLS") or "true").strip().lower() in ("1", "true", "yes")
    # HTTPS Email APIs (Port 443 - works on Render Free Tier where outbound SMTP ports 25/465/587 are blocked!)
    BREVO_API_KEY = os.environ.get("BREVO_API_KEY", "").strip()
    RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "").strip()
    _smtp_configured = bool(BREVO_API_KEY or RESEND_API_KEY or (SMTP_HOST and SMTP_USER and SMTP_PASSWORD))
    _otp_demo_env = os.environ.get("OTP_DEMO_MODE", "").strip().lower()
    OTP_DEMO_MODE = (_otp_demo_env in ("1", "true", "yes")) if _otp_demo_env else (not _smtp_configured)
    # Optional inbox override for accounts still using placeholder emails (@attendance.studio, @student.local, etc.)
    # Falls back automatically to active SMTP_USER (from DB or env) when left unset.
    ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "").strip()

    # SMS Gateway Configuration (Fast2SMS India HTTPS API or Twilio REST API - optional)
    FAST2SMS_API_KEY = os.environ.get("FAST2SMS_API_KEY", "").strip()
    TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID", "").strip()
    TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
    TWILIO_FROM_NUMBER = os.environ.get("TWILIO_FROM_NUMBER", "").strip()

os.makedirs(Config.UPLOAD_FOLDER, exist_ok=True)

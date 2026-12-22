import datetime
import hashlib
import hmac
import secrets
import time

from backend.core.config import Config
from backend.models.database import db
from backend.services.audit_service import audit_service
from backend.services.email_service import email_service
from backend.services.sms_service import sms_service, mask_phone

ROLE_LABELS = {
    "admin": "Administrator",
    "teacher_hr": "Teacher / Faculty",
    "student_employee": "Student / Employee",
}


def normalize_role(role: str) -> str:
    """Normalizes role aliases to canonical database role keys."""
    if not role:
        return ""
    r = str(role).strip().lower()
    if r in ("admin", "administrator"):
        return "admin"
    if r in ("teacher", "teacher_hr", "faculty", "hr", "staff", "instructor", "professor"):
        return "teacher_hr"
    if r in ("student", "employee", "student_employee"):
        return "student_employee"
    return r


def get_role_label(role: str) -> str:
    return ROLE_LABELS.get(normalize_role(role), role or "User")


def mask_email(email: str) -> str:
    """Masks an email address for display (e.g. a***@gmail.com)."""
    if not email or "@" not in email:
        return "your registered email"
    local, domain = email.split("@", 1)
    if len(local) <= 2:
        masked_local = local[0] + "*" * max(len(local) - 1, 1)
    else:
        masked_local = local[:2] + "*" * min(len(local) - 2, 5)
    return f"{masked_local}@{domain}"


def _hash_otp(otp_code: str, salt: str) -> str:
    """Computes an HMAC-SHA256 hash of a salted OTP using the server secret."""
    msg = f"{salt}:{otp_code}".encode("utf-8")
    return hmac.new(Config.SECRET_KEY.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def _generate_otp_code() -> str:
    """Generates a cryptographically secure 6-digit numeric OTP."""
    return f"{secrets.randbelow(1_000_000):06d}"


def _normalize_channel(channel: str) -> str:
    c = str(channel or "auto").strip().lower()
    if c in ("sms", "phone", "mobile"):
        return "sms"
    if c == "email":
        return "email"
    return "auto"


def _resolve_channel(requested: str, email: str, phone: str) -> tuple[str, str | None]:
    """Resolves effective delivery channel ('email' or 'sms') or returns error message."""
    req = _normalize_channel(requested)
    has_email = bool(email and "@" in email)
    has_phone = bool(phone and str(phone).strip())
    smtp_ready = email_service.get_effective_config()["configured"]
    sms_ready = sms_service.get_effective_config()["configured"]

    if req == "sms":
        if not has_phone:
            return "", "No phone number is registered for this account. Try Email OTP or add a phone number in My Profile."
        return "sms", None
    if req == "email":
        if not has_email:
            return "", "No email address is registered for this account. Try Phone (SMS) OTP or add an email in My Profile."
        return "email", None

    # Auto selection: prefer a live configured channel first
    if smtp_ready and has_email:
        return "email", None
    if sms_ready and has_phone:
        return "sms", None
    if has_email:
        return "email", None
    if has_phone:
        return "sms", None
    return "email", None  # fallback for demo mode if neither is set


PLACEHOLDER_EMAIL_SUFFIXES = (
    "@attendance.studio",
    "@student.local",
    ".local",
    ".invalid",
    "@domain.com",
    "@example.com",
)


def _is_placeholder_email(email: str) -> bool:
    e = str(email or "").strip().lower()
    if not e or "@" not in e:
        return True
    return any(e.endswith(suf) for suf in PLACEHOLDER_EMAIL_SUFFIXES)


def _resolve_email_target(email: str, smtp_cfg: dict) -> tuple[str, bool]:
    """
    Returns (target_email, used_fallback).
    Routes placeholder/unregistered emails (e.g. admin@attendance.studio, @student.local)
    to ADMIN_EMAIL / SMTP_USER when SMTP is configured so admins are never locked out.
    """
    fallback = (Config.ADMIN_EMAIL or smtp_cfg.get("smtp_user") or "").strip()
    if _is_placeholder_email(email) and fallback and "@" in fallback:
        return fallback, True
    return email, False


def send_otp_email(to_email: str, otp_code: str, purpose: str, user_name: str, role: str) -> tuple[bool, str, str, bool, str]:
    """
    Sends an OTP code via effective email config (Brevo/Resend HTTPS API or SMTP).
    Returns (sent_live, delivery_channel, target_email_used, used_fallback, error_detail).
    """
    smtp_cfg = email_service.get_effective_config()
    if not smtp_cfg["configured"]:
        return False, "demo", to_email, False, ""

    target_email, used_fallback = _resolve_email_target(to_email, smtp_cfg)
    if not target_email:
        return False, "demo", to_email, False, ""

    role_label = get_role_label(role)
    action_text = "Sign-In Verification" if purpose == "login" else "Password Reset"
    subject = f"Attendance Studio - {action_text} OTP for {user_name}: {otp_code}"
    fallback_note_plain = (
        f"\nNote: Delivered to your admin/SMTP inbox because '{to_email or 'no email'}' is a placeholder address. "
        f"Update your real email under My Profile once logged in.\n"
        if used_fallback
        else ""
    )
    fallback_note_html = (
        f'<p style="margin: 12px 0 0; padding: 8px 10px; background: rgba(245,158,11,0.12); '
        f'border: 1px solid rgba(245,158,11,0.35); border-radius: 6px; font-size: 11.5px; color: #fcd34d;">'
        f'Delivered to your admin inbox because <strong>{to_email or "no email"}</strong> is a placeholder address. '
        f'Update your real email under <em>My Profile</em> after signing in.</p>'
        if used_fallback
        else ""
    )

    plain_body = (
        f"Hello {user_name},\n\n"
        f"Your 6-digit One-Time Password (OTP) for {action_text} ({role_label}) is:\n\n"
        f"    {otp_code}\n\n"
        f"This code will expire in {Config.OTP_EXPIRY_MINUTES} minutes.\n"
        f"{fallback_note_plain}"
        f"If you did not request this code, please ignore this email or contact your administrator.\n\n"
        f"- Attendance Studio 2.0 Security Team"
    )

    html_body = f"""
    <div style="font-family: Inter, Arial, sans-serif; max-width: 480px; margin: 0 auto; padding: 24px; background: #0f172a; color: #f1f5f9; border-radius: 12px;">
      <h2 style="margin: 0 0 8px; color: #ffffff;">Attendance Studio 2.0</h2>
      <p style="margin: 0 0 20px; color: #94a3b8; font-size: 13px;">{action_text} &bull; {role_label}</p>
      <p style="margin: 0 0 12px; font-size: 14px;">Hello <strong>{user_name}</strong>,</p>
      <p style="margin: 0 0 18px; font-size: 14px; color: #cbd5e1;">Use the following 6-digit verification code to continue:</p>
      <div style="text-align: center; padding: 16px; background: #1e293b; border: 1px solid #334155; border-radius: 10px; font-size: 32px; letter-spacing: 8px; font-weight: 700; color: #38bdf8;">
        {otp_code}
      </div>
      {fallback_note_html}
      <p style="margin: 18px 0 0; font-size: 12px; color: #94a3b8;">
        This OTP expires in <strong>{Config.OTP_EXPIRY_MINUTES} minutes</strong>. Never share this code with anyone.
      </p>
    </div>
    """

    ok, err = email_service.send_email(target_email, subject, plain_body, html_body=html_body)
    if ok:
        return True, "email", target_email, used_fallback, ""
    print(f"[OTP Email Error] Failed to send OTP to {target_email}: {err}")
    return False, ("demo" if Config.OTP_DEMO_MODE else "failed"), target_email, used_fallback, err


def send_otp_sms(to_phone: str, otp_code: str, purpose: str, user_name: str, role: str) -> tuple[bool, str]:
    """Sends an OTP code via Twilio SMS if configured."""
    sms_cfg = sms_service.get_effective_config()
    if not (sms_cfg["configured"] and to_phone):
        return False, "demo"

    action_text = "Sign-In" if purpose == "login" else "Password Reset"
    body = f"Attendance Studio {action_text} OTP: {otp_code}. Valid for {Config.OTP_EXPIRY_MINUTES} min. Do not share this code."
    ok, err = sms_service.send_sms(to_phone, body)
    if ok:
        return True, "sms"
    print(f"[OTP SMS Error] Failed to send SMS OTP to {to_phone}: {err}")
    return False, "demo" if Config.OTP_DEMO_MODE else "failed"


def _dispatch_otp(channel: str, email: str, phone: str, otp_code: str, purpose: str, full_name: str, role: str) -> tuple[bool, str, str, bool, str]:
    """Dispatches OTP via resolved channel. Returns (sent_live, delivery_channel, masked_target, used_fallback, error_detail)."""
    if channel == "sms":
        sent_live, delivery = send_otp_sms(phone, otp_code, purpose, full_name, role)
        return sent_live, delivery, mask_phone(phone), False, ""
    sent_live, delivery, used_email, used_fallback, err_detail = send_otp_email(email, otp_code, purpose, full_name, role)
    return sent_live, delivery, mask_email(used_email), used_fallback, err_detail


class OTPService:
    """Manages secure OTP generation, Email/SMS delivery, rate-limiting, and verification."""

    @staticmethod
    def issue_challenge(user_row: dict, purpose: str, ip_address: str = None, channel: str = "auto") -> dict:
        """Creates a new OTP challenge for a user, invalidating previous pending ones."""
        if purpose not in ("login", "password_reset"):
            return {"success": False, "message": "Invalid OTP purpose."}

        user_id = user_row["id"]
        username = user_row["username"]
        email = user_row.get("email") or ""
        phone = user_row.get("phone") or ""
        role = user_row["role"]
        full_name = user_row.get("full_name") or username

        resolved_channel, ch_err = _resolve_channel(channel, email, phone)
        if ch_err:
            return {"success": False, "message": ch_err}

        now_ts = int(time.time())
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ttl_seconds = Config.OTP_EXPIRY_MINUTES * 60
        expires_at = now_ts + ttl_seconds

        otp_code = _generate_otp_code()
        otp_salt = secrets.token_hex(16)
        otp_hash = _hash_otp(otp_code, otp_salt)
        challenge_id = secrets.token_urlsafe(24)

        sent_live, delivery_channel, masked_target, used_fallback, err_detail = _dispatch_otp(
            resolved_channel, email, phone, otp_code, purpose, full_name, role
        )
        if delivery_channel == "failed":
            label = "SMS" if resolved_channel == "sms" else "email"
            return {
                "success": False,
                "message": err_detail or f"Unable to send OTP via {label} right now. Please try another channel or contact administrator.",
            }

        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                "UPDATE otp_challenges SET used = 1 WHERE user_id = ? AND purpose = ? AND used = 0",
                (user_id, purpose),
            )
            cur.execute(
                """
                INSERT INTO otp_challenges (
                    challenge_id, user_id, purpose, channel, otp_salt, otp_hash,
                    attempts, max_attempts, verified, used, expires_at,
                    last_sent_at, ip_address, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, 0, 0, ?, ?, ?, ?)
                """,
                (
                    challenge_id,
                    user_id,
                    purpose,
                    resolved_channel,
                    otp_salt,
                    otp_hash,
                    Config.OTP_MAX_ATTEMPTS,
                    expires_at,
                    now_ts,
                    ip_address,
                    now_str,
                ),
            )
            conn.commit()

        if not sent_live:
            print(f"[OTP DEMO] purpose={purpose} channel={resolved_channel} user={username} ({role}) OTP={otp_code} (expires in {Config.OTP_EXPIRY_MINUTES}m)")

        masked_em = masked_target if resolved_channel == "email" else (mask_email(email) if email else None)
        masked_ph = mask_phone(phone) if phone else None
        channel_label = "Phone (SMS)" if resolved_channel == "sms" else "Email"

        audit_service.log_action(
            "OTP_SENT",
            user_id=user_id,
            username=username,
            details=f"Issued {purpose} OTP via {resolved_channel}/{delivery_channel} to {masked_target}{' (admin fallback)' if used_fallback else ''}",
            ip_address=ip_address,
        )

        demo_reason = "SMS gateway not configured" if resolved_channel == "sms" else "SMTP email not configured"
        fallback_msg = (
            f"A 6-digit OTP has been sent to the admin/SMTP inbox ({masked_target}) because '{email}' is a placeholder address."
            if (sent_live and used_fallback)
            else f"A 6-digit OTP has been sent via {channel_label} to {masked_target}."
        )
        resp = {
            "success": True,
            "challenge_id": challenge_id,
            "purpose": purpose,
            "role": role,
            "role_label": get_role_label(role),
            "channel": resolved_channel,
            "channel_label": channel_label,
            "delivery_channel": delivery_channel,
            "used_fallback_inbox": used_fallback,
            "masked_email": masked_em,
            "masked_phone": masked_ph,
            "masked_contact": masked_target,
            "available_channels": {
                "email": bool(email and "@" in email),
                "sms": bool(phone and str(phone).strip()),
            },
            "expires_in": ttl_seconds,
            "resend_cooldown": Config.OTP_RESEND_COOLDOWN_SECONDS,
            "message": (
                fallback_msg
                if sent_live
                else f"Demo mode active ({demo_reason}). Use the 6-digit {channel_label} OTP below to verify ({get_role_label(role)})."
            ),
        }

        if not sent_live and Config.OTP_DEMO_MODE:
            resp["demo_otp"] = otp_code

        return resp

    @staticmethod
    def resend_challenge(challenge_id: str, purpose: str, ip_address: str = None, channel: str = None) -> dict:
        """Rotates the OTP for an existing unused challenge (optionally switching email/sms channel)."""
        if not challenge_id:
            return {"success": False, "message": "Verification session not found. Please start again."}

        now_ts = int(time.time())
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT c.*, u.username, u.email, COALESCE(u.phone, e.phone) as phone,
                       u.role, u.staff_role, u.status,
                       COALESCE(e.full_name, u.full_name, u.username) as full_name
                FROM otp_challenges c
                JOIN users u ON c.user_id = u.id
                LEFT JOIN employees e ON u.employee_id = e.id
                WHERE c.challenge_id = ? AND c.purpose = ?
                """,
                (challenge_id, purpose),
            )
            row = cur.fetchone()

        if not row or row["used"]:
            return {"success": False, "message": "Verification session expired. Please request a new OTP."}

        if row["status"] != "active":
            return {"success": False, "message": "Account is disabled. Please contact administrator."}

        elapsed = now_ts - int(row["last_sent_at"])
        if elapsed < Config.OTP_RESEND_COOLDOWN_SECONDS:
            wait = Config.OTP_RESEND_COOLDOWN_SECONDS - elapsed
            return {
                "success": False,
                "message": f"Please wait {wait} seconds before requesting another OTP.",
                "retry_after": wait,
            }

        email = row["email"] or ""
        phone = row["phone"] or ""
        full_name = row["full_name"] or row["username"]
        role = row["role"]
        requested_channel = channel or row["channel"] or "auto"
        resolved_channel, ch_err = _resolve_channel(requested_channel, email, phone)
        if ch_err:
            return {"success": False, "message": ch_err}

        ttl_seconds = Config.OTP_EXPIRY_MINUTES * 60
        new_expires_at = now_ts + ttl_seconds

        otp_code = _generate_otp_code()
        otp_salt = secrets.token_hex(16)
        otp_hash = _hash_otp(otp_code, otp_salt)

        sent_live, delivery_channel, masked_target, used_fallback, err_detail = _dispatch_otp(
            resolved_channel, email, phone, otp_code, purpose, full_name, role
        )
        if delivery_channel == "failed":
            label = "SMS" if resolved_channel == "sms" else "email"
            return {"success": False, "message": err_detail or f"Unable to resend OTP via {label} right now. Please try again later."}

        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                UPDATE otp_challenges
                SET channel = ?, otp_salt = ?, otp_hash = ?, attempts = 0, verified = 0,
                    expires_at = ?, last_sent_at = ?, ip_address = ?
                WHERE challenge_id = ? AND purpose = ?
                """,
                (resolved_channel, otp_salt, otp_hash, new_expires_at, now_ts, ip_address, challenge_id, purpose),
            )
            conn.commit()

        if not sent_live:
            print(f"[OTP DEMO RESEND] purpose={purpose} channel={resolved_channel} user={row['username']} ({role}) OTP={otp_code}")

        channel_label = "Phone (SMS)" if resolved_channel == "sms" else "Email"
        audit_service.log_action(
            "OTP_RESENT",
            user_id=row["user_id"],
            username=row["username"],
            details=f"Resent {purpose} OTP via {resolved_channel}/{delivery_channel} to {masked_target}",
            ip_address=ip_address,
        )

        resp = {
            "success": True,
            "challenge_id": challenge_id,
            "channel": resolved_channel,
            "channel_label": channel_label,
            "delivery_channel": delivery_channel,
            "used_fallback_inbox": used_fallback,
            "masked_email": masked_target if resolved_channel == "email" else (mask_email(email) if email else None),
            "masked_phone": mask_phone(phone) if phone else None,
            "masked_contact": masked_target,
            "available_channels": {
                "email": bool(email and "@" in email),
                "sms": bool(phone and str(phone).strip()),
            },
            "expires_in": ttl_seconds,
            "resend_cooldown": Config.OTP_RESEND_COOLDOWN_SECONDS,
            "message": (
                f"A new 6-digit OTP has been sent via {channel_label} to {masked_target}."
                if sent_live
                else f"A new demo {channel_label} OTP has been generated for {masked_target}."
            ),
        }
        if not sent_live and Config.OTP_DEMO_MODE:
            resp["demo_otp"] = otp_code
        return resp

    @staticmethod
    def verify_challenge(challenge_id: str, otp_code: str, purpose: str, consume: bool = False, ip_address: str = None) -> dict:
        """
        Verifies an OTP code for a challenge.
        If consume=True, marks used=1 immediately (used for login OTP).
        If consume=False, marks verified=1 and leaves used=0 for follow-up password reset.
        """
        otp_clean = str(otp_code or "").strip()
        if not challenge_id:
            return {"success": False, "message": "Verification session missing. Please request a new OTP."}
        if not (len(otp_clean) == 6 and otp_clean.isdigit()):
            return {"success": False, "message": "Please enter a valid 6-digit OTP code."}

        now_ts = int(time.time())
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT c.*, u.username, u.email, COALESCE(u.phone, e.phone) as phone,
                       u.role, u.staff_role, u.employee_id, u.status,
                       COALESCE(e.full_name, u.full_name, u.username) as full_name,
                       e.employee_code, e.designation_class, e.profile_photo_path
                FROM otp_challenges c
                JOIN users u ON c.user_id = u.id
                LEFT JOIN employees e ON u.employee_id = e.id
                WHERE c.challenge_id = ? AND c.purpose = ?
                """,
                (challenge_id, purpose),
            )
            row = cur.fetchone()

            if not row:
                return {"success": False, "message": "Invalid verification session. Please request a new OTP."}

            if row["used"]:
                return {"success": False, "message": "This OTP has already been used or invalidated. Please request a new OTP."}

            if row["status"] != "active":
                return {"success": False, "message": "Account is disabled. Please contact administrator."}

            if now_ts > int(row["expires_at"]):
                cur.execute("UPDATE otp_challenges SET used = 1 WHERE id = ?", (row["id"],))
                conn.commit()
                return {"success": False, "message": "OTP has expired. Please request a new one."}

            if int(row["attempts"]) >= int(row["max_attempts"]):
                cur.execute("UPDATE otp_challenges SET used = 1 WHERE id = ?", (row["id"],))
                conn.commit()
                return {"success": False, "message": "Maximum OTP attempts exceeded. Please request a new OTP."}

            expected_hash = _hash_otp(otp_clean, row["otp_salt"])
            if not hmac.compare_digest(expected_hash, row["otp_hash"]):
                new_attempts = int(row["attempts"]) + 1
                remaining = max(int(row["max_attempts"]) - new_attempts, 0)
                if remaining == 0:
                    cur.execute(
                        "UPDATE otp_challenges SET attempts = ?, used = 1 WHERE id = ?",
                        (new_attempts, row["id"]),
                    )
                else:
                    cur.execute(
                        "UPDATE otp_challenges SET attempts = ? WHERE id = ?",
                        (new_attempts, row["id"]),
                    )
                conn.commit()
                audit_service.log_action(
                    "OTP_FAILED",
                    user_id=row["user_id"],
                    username=row["username"],
                    details=f"Invalid {purpose} OTP ({remaining} attempts left)",
                    ip_address=ip_address,
                )
                msg = (
                    "Invalid OTP. Maximum attempts reached; please request a new OTP."
                    if remaining == 0
                    else f"Invalid OTP code. {remaining} attempt(s) remaining."
                )
                return {"success": False, "message": msg}

            if consume:
                cur.execute("UPDATE otp_challenges SET verified = 1, used = 1 WHERE id = ?", (row["id"],))
            else:
                cur.execute("UPDATE otp_challenges SET verified = 1 WHERE id = ?", (row["id"],))
            conn.commit()

        audit_service.log_action(
            "OTP_VERIFIED",
            user_id=row["user_id"],
            username=row["username"],
            details=f"Verified {purpose} OTP successfully via {row['channel'] or 'email'}",
            ip_address=ip_address,
        )
        return {"success": True, "user": dict(row), "challenge_id": challenge_id}


otp_service = OTPService()

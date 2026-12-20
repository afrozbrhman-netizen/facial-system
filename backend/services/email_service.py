import base64
import datetime
import json
import smtplib
import socket
import urllib.error
import urllib.request
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from backend.core.config import Config
from backend.models.database import db
from backend.services.audit_service import audit_service


def _friendly_smtp_error(exc: Exception) -> str:
    """Returns a clear, credential-safe diagnostic message for common SMTP failures."""
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return (
            "SMTP authentication failed (Gmail rejected username/password). "
            "Make sure MAIL_PASSWORD is a 16-letter Google App Password (not your regular Gmail password)."
        )
    if isinstance(exc, (socket.timeout, TimeoutError)) or "timed out" in str(exc).lower():
        return (
            "SMTP connection timed out — Render Free Tier blocks outbound SMTP ports 25/465/587. "
            "Use BREVO_API_KEY or RESEND_API_KEY (HTTPS port 443) instead, or set OTP_DEMO_MODE=true temporarily."
        )
    if isinstance(exc, OSError) and getattr(exc, "errno", None) in (101, 111, 113, 10013, 10060, 10061):
        return (
            "SMTP port blocked or unreachable — Render Free Tier blocks outbound SMTP ports 25/465/587. "
            "Use BREVO_API_KEY or RESEND_API_KEY (HTTPS port 443) instead, or set OTP_DEMO_MODE=true temporarily."
        )
    return f"Email delivery error: {type(exc).__name__}"


class EmailService:
    """
    Central outbound email service.
    Supports:
    1. Brevo HTTPS API (BREVO_API_KEY) — port 443, works on Render Free Tier (recommended).
    2. Resend HTTPS API (RESEND_API_KEY) — port 443, works on Render Free Tier.
    3. Standard SMTP (Admin UI email_config DB row or SMTP_* / MAIL_* env vars).
    """

    @staticmethod
    def get_effective_config() -> dict:
        """Loads effective email delivery configuration (HTTPS API > DB SMTP > Env SMTP)."""
        sender_fallback = (
            Config.SMTP_FROM
            or Config.SMTP_USER
            or Config.ADMIN_EMAIL
            or "onboarding@resend.dev"
        )
        if Config.BREVO_API_KEY:
            return {
                "configured": True,
                "source": "brevo_api",
                "provider": "brevo",
                "smtp_host": "api.brevo.com (HTTPS)",
                "smtp_port": 443,
                "smtp_user": Config.SMTP_USER or sender_fallback,
                "smtp_password": "",
                "smtp_from": Config.SMTP_FROM or Config.SMTP_USER or sender_fallback,
                "use_tls": True,
                "enabled": True,
            }
        if Config.RESEND_API_KEY:
            return {
                "configured": True,
                "source": "resend_api",
                "provider": "resend",
                "smtp_host": "api.resend.com (HTTPS)",
                "smtp_port": 443,
                "smtp_user": Config.SMTP_USER or sender_fallback,
                "smtp_password": "",
                "smtp_from": Config.SMTP_FROM or "onboarding@resend.dev",
                "use_tls": True,
                "enabled": True,
            }

        row = None
        try:
            with db.get_connection() as conn:
                cur = conn.cursor()
                cur.execute("SELECT * FROM email_config WHERE id = 1")
                r = cur.fetchone()
                if r:
                    row = dict(r)
        except Exception:
            row = None

        if row and (row.get("enabled") or row.get("smtp_host")):
            host = (row.get("smtp_host") or "").strip()
            user = (row.get("smtp_user") or "").strip()
            pwd = row.get("smtp_password") or ""
            from_addr = (row.get("smtp_from") or "").strip() or user
            port = int(row.get("smtp_port") or 587)
            use_tls = bool(row.get("use_tls", 1))
            enabled = bool(row.get("enabled", 0))
            if host and user and pwd and enabled:
                return {
                    "configured": True,
                    "source": "database",
                    "provider": "smtp",
                    "smtp_host": host,
                    "smtp_port": port,
                    "smtp_user": user,
                    "smtp_password": pwd,
                    "smtp_from": from_addr,
                    "use_tls": use_tls,
                    "enabled": enabled,
                }

        if Config.SMTP_HOST and Config.SMTP_USER and Config.SMTP_PASSWORD:
            return {
                "configured": True,
                "source": "environment",
                "provider": "smtp",
                "smtp_host": Config.SMTP_HOST,
                "smtp_port": Config.SMTP_PORT,
                "smtp_user": Config.SMTP_USER,
                "smtp_password": Config.SMTP_PASSWORD,
                "smtp_from": Config.SMTP_FROM,
                "use_tls": Config.SMTP_USE_TLS,
                "enabled": True,
            }

        return {
            "configured": False,
            "source": "none",
            "provider": "none",
            "smtp_host": (row or {}).get("smtp_host", "") or Config.SMTP_HOST,
            "smtp_port": int((row or {}).get("smtp_port") or Config.SMTP_PORT or 587),
            "smtp_user": (row or {}).get("smtp_user", "") or Config.SMTP_USER,
            "smtp_password": "",
            "smtp_from": (row or {}).get("smtp_from", "") or Config.SMTP_FROM,
            "use_tls": bool((row or {}).get("use_tls", 1)),
            "enabled": bool((row or {}).get("enabled", 0)),
        }

    @staticmethod
    def get_public_status() -> dict:
        """Returns non-sensitive email configuration status for Admin UI."""
        cfg = EmailService.get_effective_config()
        has_db_password = False
        try:
            with db.get_connection() as conn:
                cur = conn.cursor()
                cur.execute("SELECT smtp_password FROM email_config WHERE id = 1")
                r = cur.fetchone()
                has_db_password = bool(r and r["smtp_password"])
        except Exception:
            pass
        return {
            "configured": cfg["configured"],
            "source": cfg["source"],
            "provider": cfg.get("provider", "none"),
            "smtp_host": cfg["smtp_host"],
            "smtp_port": cfg["smtp_port"],
            "smtp_user": cfg["smtp_user"],
            "smtp_from": cfg["smtp_from"],
            "use_tls": cfg["use_tls"],
            "enabled": cfg["enabled"],
            "has_password": has_db_password or bool(Config.SMTP_PASSWORD or Config.BREVO_API_KEY or Config.RESEND_API_KEY),
            "otp_demo_mode": (not cfg["configured"]) and Config.OTP_DEMO_MODE,
        }

    @staticmethod
    def save_config(data: dict, actor: str = "Admin") -> dict:
        """Persists SMTP settings into SQLite/PostgreSQL (keeping existing password if omitted/blank)."""
        host = str(data.get("smtp_host", "")).strip()
        port = int(data.get("smtp_port") or 587)
        user = str(data.get("smtp_user", "")).strip()
        new_password = data.get("smtp_password")
        smtp_from = str(data.get("smtp_from", "")).strip() or user
        use_tls = 1 if data.get("use_tls", True) else 0
        enabled = 1 if data.get("enabled", False) else 0
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if enabled and (not host or not user):
            return {"success": False, "message": "SMTP Host and Username/Email are required when enabling SMTP."}
        if not (1 <= port <= 65535):
            return {"success": False, "message": "SMTP Port must be between 1 and 65535."}

        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT smtp_password FROM email_config WHERE id = 1")
            existing = cur.fetchone()
            final_pwd = existing["smtp_password"] if existing else ""
            if new_password is not None and str(new_password) != "":
                final_pwd = str(new_password).strip()
                if "gmail.com" in host.lower():
                    final_pwd = final_pwd.replace(" ", "")

            if enabled and not final_pwd:
                return {"success": False, "message": "SMTP Password (or App Password) is required when enabling SMTP."}

            cur.execute(
                """
                INSERT INTO email_config (id, smtp_host, smtp_port, smtp_user, smtp_password, smtp_from, use_tls, enabled, updated_at)
                VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    smtp_host = excluded.smtp_host,
                    smtp_port = excluded.smtp_port,
                    smtp_user = excluded.smtp_user,
                    smtp_password = excluded.smtp_password,
                    smtp_from = excluded.smtp_from,
                    use_tls = excluded.use_tls,
                    enabled = excluded.enabled,
                    updated_at = excluded.updated_at
                """,
                (host, port, user, final_pwd, smtp_from, use_tls, enabled, now_str),
            )
            conn.commit()

        audit_service.log_action(
            "UPDATE_SMTP_CONFIG",
            username=actor,
            details=f"SMTP {'enabled' if enabled else 'disabled'} ({host}:{port})",
        )
        return {
            "success": True,
            "message": "SMTP email settings saved successfully.",
            "smtp": EmailService.get_public_status(),
        }

    @staticmethod
    def _send_via_brevo(recipients: list, subject: str, plain_body: str, html_body: str, sender: str, attachments: list = None) -> tuple[bool, str]:
        payload = {
            "sender": {"email": sender, "name": "Attendance Studio 2.0"},
            "to": [{"email": r} for r in recipients],
            "subject": subject,
            "textContent": plain_body,
        }
        if html_body:
            payload["htmlContent"] = html_body
        if attachments:
            payload["attachment"] = [
                {
                    "name": att["filename"],
                    "content": base64.b64encode(att["bytes"]).decode("ascii"),
                }
                for att in attachments
            ]
        req = urllib.request.Request(
            "https://api.brevo.com/v3/smtp/email",
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "api-key": Config.BREVO_API_KEY,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                if 200 <= resp.status < 300:
                    return True, "sent"
                return False, f"Brevo API HTTP {resp.status}"
        except urllib.error.HTTPError as exc:
            err_txt = exc.read().decode("utf-8", errors="ignore")
            print(f"[EmailService] Brevo HTTP {exc.code}: {err_txt}")
            return False, f"Brevo API error (HTTP {exc.code}). Verify BREVO_API_KEY and verified sender email."
        except Exception as exc:
            print(f"[EmailService] Brevo error: {exc}")
            return False, f"Brevo API error: {type(exc).__name__}"

    @staticmethod
    def _send_via_resend(recipients: list, subject: str, plain_body: str, html_body: str, sender: str, attachments: list = None) -> tuple[bool, str]:
        payload = {
            "from": sender,
            "to": recipients,
            "subject": subject,
            "text": plain_body,
        }
        if html_body:
            payload["html"] = html_body
        if attachments:
            payload["attachments"] = [
                {
                    "filename": att["filename"],
                    "content": base64.b64encode(att["bytes"]).decode("ascii"),
                }
                for att in attachments
            ]
        req = urllib.request.Request(
            "https://api.resend.com/emails",
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"Bearer {Config.RESEND_API_KEY}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                if 200 <= resp.status < 300:
                    return True, "sent"
                return False, f"Resend API HTTP {resp.status}"
        except urllib.error.HTTPError as exc:
            err_txt = exc.read().decode("utf-8", errors="ignore")
            print(f"[EmailService] Resend HTTP {exc.code}: {err_txt}")
            return False, f"Resend API error (HTTP {exc.code}). Verify RESEND_API_KEY and sender domain."
        except Exception as exc:
            print(f"[EmailService] Resend error: {exc}")
            return False, f"Resend API error: {type(exc).__name__}"

    @staticmethod
    def send_email(
        to_emails,
        subject: str,
        plain_body: str,
        html_body: str = None,
        attachments: list = None,
    ) -> tuple[bool, str]:
        """
        Sends an email using Brevo/Resend HTTPS API (port 443) or SMTP fallback.
        attachments: list of dicts {"filename": str, "bytes": bytes, "mime_type": str}
        Returns (success, error_or_status).
        """
        cfg = EmailService.get_effective_config()
        if not cfg["configured"]:
            return False, "Email provider is not configured or enabled."

        recipients = [e.strip() for e in ([to_emails] if isinstance(to_emails, str) else list(to_emails)) if e and "@" in e]
        if not recipients:
            return False, "No valid recipient email address provided."

        if cfg["source"] == "brevo_api":
            return EmailService._send_via_brevo(recipients, subject, plain_body, html_body, cfg["smtp_from"], attachments)
        if cfg["source"] == "resend_api":
            return EmailService._send_via_resend(recipients, subject, plain_body, html_body, cfg["smtp_from"], attachments)

        smtp_pwd = cfg["smtp_password"]
        if "gmail.com" in (cfg["smtp_host"] or "").lower():
            smtp_pwd = smtp_pwd.replace(" ", "")

        try:
            if attachments:
                msg = MIMEMultipart("mixed")
                body_part = MIMEMultipart("alternative")
                body_part.attach(MIMEText(plain_body, "plain"))
                if html_body:
                    body_part.attach(MIMEText(html_body, "html"))
                msg.attach(body_part)
                for att in attachments:
                    mime_str = att.get("mime_type", "application/octet-stream")
                    maintype, subtype = (mime_str.split("/", 1) + ["octet-stream"])[:2]
                    part = MIMEBase(maintype, subtype)
                    part.set_payload(att["bytes"])
                    encoders.encode_base64(part)
                    part.add_header("Content-Disposition", f'attachment; filename="{att["filename"]}"')
                    msg.attach(part)
            else:
                msg = MIMEMultipart("alternative")
                msg.attach(MIMEText(plain_body, "plain"))
                if html_body:
                    msg.attach(MIMEText(html_body, "html"))

            msg["Subject"] = subject
            msg["From"] = cfg["smtp_from"]
            msg["To"] = ", ".join(recipients)

            with smtplib.SMTP(cfg["smtp_host"], cfg["smtp_port"], timeout=8) as server:
                if cfg["use_tls"]:
                    server.starttls()
                server.login(cfg["smtp_user"], smtp_pwd)
                server.sendmail(cfg["smtp_from"], recipients, msg.as_string())
            return True, "sent"
        except Exception as exc:
            print(f"[EmailService] SMTP error: {exc}")
            return False, _friendly_smtp_error(exc)


email_service = EmailService()

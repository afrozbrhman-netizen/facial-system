import base64
import datetime
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from backend.core.config import Config
from backend.models.database import db
from backend.services.audit_service import audit_service


def normalize_phone(phone: str) -> str:
    """Strips spaces, dashes, brackets, and dots while preserving an optional leading '+'."""
    if not phone:
        return ""
    s = str(phone).strip()
    has_plus = s.startswith("+")
    digits = re.sub(r"\D", "", s)
    if not digits:
        return ""
    return f"+{digits}" if has_plus else digits


def phone_digits(phone: str) -> str:
    return re.sub(r"\D", "", str(phone or ""))


def is_valid_phone(phone: str) -> bool:
    digits = phone_digits(phone)
    return 10 <= len(digits) <= 15


def indian_10_digit_phone(phone: str) -> str:
    """Extracts a 10-digit Indian mobile number for Fast2SMS (strips +91 / 91 / leading 0)."""
    digits = phone_digits(phone)
    if len(digits) == 10:
        return digits
    if len(digits) == 12 and digits.startswith("91"):
        return digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        return digits[1:]
    return ""


def phones_match(a: str, b: str) -> bool:
    da, db_digits = phone_digits(a), phone_digits(b)
    if not da or not db_digits:
        return False
    if da == db_digits:
        return True
    # Allow matching local 10-digit input against country-coded stored numbers (e.g. +919876543210 vs 9876543210)
    return len(da) >= 10 and len(db_digits) >= 10 and da[-10:] == db_digits[-10:]


def mask_phone(phone: str) -> str:
    """Masks a phone number for UI display (e.g. +91 ******3210 or ******3210)."""
    norm = normalize_phone(phone)
    if not norm:
        return "your registered phone"
    digits = phone_digits(norm)
    if len(digits) <= 4:
        return "*" * len(digits)
    last4 = digits[-4:]
    if norm.startswith("+") and len(digits) > 10:
        cc = digits[:-10]
        return f"+{cc} {'*' * 6}{last4}"
    return f"{'*' * max(len(digits) - 4, 4)}{last4}"


class SmsService:
    """Central SMS OTP & alert gateway (Fast2SMS HTTPS API for India, or Twilio REST API via stdlib urllib)."""

    @staticmethod
    def get_effective_config() -> dict:
        if Config.FAST2SMS_API_KEY:
            return {
                "configured": True,
                "source": "fast2sms_api",
                "provider": "fast2sms",
                "account_sid": "",
                "auth_token": "",
                "from_number": "Fast2SMS (Quick SMS)",
                "enabled": True,
            }

        row = None
        try:
            with db.get_connection() as conn:
                cur = conn.cursor()
                cur.execute("SELECT * FROM sms_config WHERE id = 1")
                r = cur.fetchone()
                if r:
                    row = dict(r)
        except Exception:
            row = None

        if row and (row.get("enabled") or row.get("account_sid")):
            sid = (row.get("account_sid") or "").strip()
            token = row.get("auth_token") or ""
            from_num = (row.get("from_number") or "").strip()
            enabled = bool(row.get("enabled", 0))
            if sid and token and from_num and enabled:
                return {
                    "configured": True,
                    "source": "database",
                    "provider": row.get("provider") or "twilio",
                    "account_sid": sid,
                    "auth_token": token,
                    "from_number": from_num,
                    "enabled": True,
                }

        if Config.TWILIO_ACCOUNT_SID and Config.TWILIO_AUTH_TOKEN and Config.TWILIO_FROM_NUMBER:
            return {
                "configured": True,
                "source": "environment",
                "provider": "twilio",
                "account_sid": Config.TWILIO_ACCOUNT_SID,
                "auth_token": Config.TWILIO_AUTH_TOKEN,
                "from_number": Config.TWILIO_FROM_NUMBER,
                "enabled": True,
            }

        return {
            "configured": False,
            "source": "none",
            "provider": (row or {}).get("provider") or "twilio",
            "account_sid": (row or {}).get("account_sid", "") or Config.TWILIO_ACCOUNT_SID,
            "auth_token": "",
            "from_number": (row or {}).get("from_number", "") or Config.TWILIO_FROM_NUMBER,
            "enabled": bool((row or {}).get("enabled", 0)),
        }

    @staticmethod
    def get_public_status() -> dict:
        cfg = SmsService.get_effective_config()
        has_token = bool(Config.TWILIO_AUTH_TOKEN or Config.FAST2SMS_API_KEY)
        try:
            with db.get_connection() as conn:
                cur = conn.cursor()
                cur.execute("SELECT auth_token FROM sms_config WHERE id = 1")
                r = cur.fetchone()
                has_token = has_token or bool(r and r["auth_token"])
        except Exception:
            pass
        return {
            "configured": cfg["configured"],
            "source": cfg["source"],
            "provider": cfg["provider"],
            "account_sid": cfg["account_sid"],
            "from_number": cfg["from_number"],
            "enabled": cfg["enabled"],
            "has_auth_token": has_token,
        }

    @staticmethod
    def save_config(data: dict, actor: str = "Admin") -> dict:
        sid = str(data.get("account_sid", "")).strip()
        new_token = data.get("auth_token")
        from_num = normalize_phone(data.get("from_number", ""))
        enabled = 1 if data.get("enabled", False) else 0
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if enabled and (not sid or not from_num):
            return {"success": False, "message": "Twilio Account SID and From Number are required when enabling SMS."}

        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT auth_token FROM sms_config WHERE id = 1")
            existing = cur.fetchone()
            final_token = existing["auth_token"] if existing else ""
            if new_token is not None and str(new_token) != "":
                final_token = str(new_token)
            if enabled and not final_token:
                return {"success": False, "message": "Twilio Auth Token is required when enabling SMS."}

            cur.execute(
                """
                INSERT INTO sms_config (id, provider, account_sid, auth_token, from_number, enabled, updated_at)
                VALUES (1, 'twilio', ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    account_sid = excluded.account_sid,
                    auth_token = excluded.auth_token,
                    from_number = excluded.from_number,
                    enabled = excluded.enabled,
                    updated_at = excluded.updated_at
                """,
                (sid, final_token, from_num, enabled, now_str),
            )
            conn.commit()

        audit_service.log_action(
            "UPDATE_SMS_CONFIG",
            username=actor,
            details=f"SMS Gateway {'enabled' if enabled else 'disabled'} (Twilio)",
        )
        return {
            "success": True,
            "message": "SMS gateway settings saved successfully.",
            "sms": SmsService.get_public_status(),
        }

    @staticmethod
    def _send_via_fast2sms(to_phone: str, body: str) -> tuple[bool, str]:
        num10 = indian_10_digit_phone(to_phone)
        if not num10:
            return False, "Fast2SMS requires a valid 10-digit Indian mobile number (with or without +91)."

        url = "https://www.fast2sms.com/dev/bulkV2"
        payload = json.dumps({
            "route": "q",
            "message": body,
            "numbers": num10,
        }).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            method="POST",
            headers={
                "authorization": Config.FAST2SMS_API_KEY,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8", errors="ignore")
                try:
                    data = json.loads(raw) if raw else {}
                except Exception:
                    data = {}
                if 200 <= resp.status < 300 and data.get("return") is True:
                    return True, "sent"
                msg = data.get("message")
                if isinstance(msg, list):
                    msg = " ".join(str(x) for x in msg)
                return False, f"Fast2SMS error: {msg or f'HTTP {resp.status}'}"
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="ignore")
            print(f"[SmsService] Fast2SMS error {exc.code}: {err_body}")
            try:
                err_json = json.loads(err_body)
                msg = err_json.get("message")
                if isinstance(msg, list):
                    msg = " ".join(str(x) for x in msg)
                if msg:
                    return False, f"Fast2SMS error (HTTP {exc.code}): {msg}"
            except Exception:
                pass
            return False, f"Fast2SMS HTTP {exc.code}"
        except Exception as exc:
            print(f"[SmsService] Fast2SMS send error: {exc}")
            return False, f"Fast2SMS error: {type(exc).__name__}"

    @staticmethod
    def _send_via_twilio(cfg: dict, norm_to: str, body: str) -> tuple[bool, str]:
        url = f"https://api.twilio.com/2010-04-01/Accounts/{cfg['account_sid']}/Messages.json"
        payload = urllib.parse.urlencode({
            "To": norm_to,
            "From": cfg["from_number"],
            "Body": body,
        }).encode("utf-8")
        creds = f"{cfg['account_sid']}:{cfg['auth_token']}".encode("utf-8")
        auth_header = "Basic " + base64.b64encode(creds).decode("ascii")

        req = urllib.request.Request(
            url,
            data=payload,
            method="POST",
            headers={
                "Authorization": auth_header,
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                if 200 <= resp.status < 300:
                    return True, "sent"
                return False, f"Twilio HTTP {resp.status}"
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="ignore")
            print(f"[SmsService] Twilio error {exc.code}: {err_body}")
            try:
                err_json = json.loads(err_body)
                code = err_json.get("code")
                msg = err_json.get("message", "")
                if msg:
                    code_txt = f" ({code})" if code is not None else ""
                    return False, f"Twilio HTTP {exc.code}{code_txt}: {msg}"
            except Exception:
                pass
            return False, f"Twilio HTTP {exc.code}"
        except Exception as exc:
            print(f"[SmsService] SMS send error: {exc}")
            return False, str(exc)

    @staticmethod
    def send_sms(to_phone: str, body: str) -> tuple[bool, str]:
        cfg = SmsService.get_effective_config()
        if not cfg["configured"]:
            return False, "SMS gateway is not configured or enabled."
        norm_to = normalize_phone(to_phone)
        if not is_valid_phone(norm_to):
            return False, "Invalid recipient phone number."
        if cfg.get("provider") == "fast2sms":
            return SmsService._send_via_fast2sms(norm_to, body)
        return SmsService._send_via_twilio(cfg, norm_to, body)


sms_service = SmsService()

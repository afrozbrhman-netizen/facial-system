import datetime
from backend.core.config import Config
from backend.models.database import db
from backend.core.security import hash_password, verify_password, create_token, decode_token
from backend.services.audit_service import audit_service
from backend.services.otp_service import otp_service, normalize_role, get_role_label
from backend.services.sms_service import normalize_phone, is_valid_phone, phones_match

class AuthService:
    """Authentication and User Lifecycle Management with RBAC, Email/Phone Login & OTP Verification."""

    @staticmethod
    def _find_user(identifier: str, role_hint: str = None) -> tuple[dict | None, str | None]:
        """
        Finds user by username, email, employee_code, or phone number (supports +country code & spaces).
        Returns (user_dict, error_message).
        """
        val = str(identifier or "").strip()
        if not val:
            return None, None

        with db.get_connection() as conn:
            cur = conn.cursor()
            # 1. Exact case-insensitive match on username, email, or employee_code
            cur.execute("""
                SELECT u.id, u.username, u.email, COALESCE(u.phone, e.phone) as phone,
                       u.password_hash, u.role, u.staff_role, u.employee_id, u.status,
                       COALESCE(e.full_name, u.full_name, u.username) as full_name,
                       e.employee_code, e.designation_class, e.profile_photo_path
                FROM users u
                LEFT JOIN employees e ON u.employee_id = e.id
                WHERE (LOWER(u.username) = LOWER(?) OR LOWER(u.email) = LOWER(?) OR LOWER(e.employee_code) = LOWER(?))
            """, (val, val, val))
            row = cur.fetchone()
            if row:
                return dict(row), None

            # 2. Phone number match (normalized digits / last 10 digits)
            if is_valid_phone(val) and "@" not in val:
                cur.execute("""
                    SELECT u.id, u.username, u.email, COALESCE(u.phone, e.phone) as phone,
                           u.password_hash, u.role, u.staff_role, u.employee_id, u.status,
                           COALESCE(e.full_name, u.full_name, u.username) as full_name,
                           e.employee_code, e.designation_class, e.profile_photo_path
                    FROM users u
                    LEFT JOIN employees e ON u.employee_id = e.id
                    WHERE u.phone IS NOT NULL OR e.phone IS NOT NULL
                """)
                matches = [dict(r) for r in cur.fetchall() if phones_match(val, r["phone"])]
                if role_hint:
                    norm_role = normalize_role(role_hint)
                    filtered = [m for m in matches if normalize_role(m["role"]) == norm_role]
                    if filtered:
                        matches = filtered
                if len(matches) == 1:
                    return matches[0], None
                if len(matches) > 1:
                    return None, "Multiple accounts share this phone number. Please enter your username or email instead."

        return None, None

    @staticmethod
    def _session_ttl_hours(role: str, remember_me: bool) -> int:
        if not remember_me:
            return Config.JWT_EXPIRATION_HOURS
        norm_role = normalize_role(role)
        if norm_role == "admin":
            return Config.REMEMBER_ME_DAYS_ADMIN * 24
        return Config.REMEMBER_ME_DAYS_USER * 24

    @staticmethod
    def _issue_login_session(user: dict, ip_address: str = None, remember_me: bool = True) -> dict:
        """Updates last_login, creates revocable access token, writes audit log, and returns session payload."""
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        user_id = user.get("user_id") if "user_id" in user else user["id"]
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("UPDATE users SET last_login = ? WHERE id = ?", (now_str, user_id))
            cur.execute("SELECT COALESCE(token_version, 1) FROM users WHERE id = ?", (user_id,))
            tv_row = cur.fetchone()
            token_version = int(tv_row[0]) if tv_row and tv_row[0] is not None else 1
            conn.commit()

        ttl_hours = AuthService._session_ttl_hours(user["role"], remember_me)
        payload = {
            "id": user_id,
            "username": user["username"],
            "email": user["email"],
            "role": user["role"],
            "employee_id": user["employee_id"],
            "full_name": user["full_name"] or user["username"],
            "token_type": "access",
            "tv": token_version,
            "rem": bool(remember_me),
        }
        token = create_token(payload, expires_in_seconds=ttl_hours * 3600)

        audit_service.log_action(
            "LOGIN_SUCCESS",
            user_id=user_id,
            username=user["username"],
            details=f"Successful sign-in (remember_me={bool(remember_me)}, ttl={ttl_hours}h)",
            ip_address=ip_address,
        )

        return {
            "success": True,
            "message": "Login successful.",
            "token": token,
            "remember_me": bool(remember_me),
            "expires_in_hours": ttl_hours,
            "user": {
                "id": user_id,
                "username": user["username"],
                "email": user["email"],
                "phone": user.get("phone"),
                "role": user["role"],
                "staff_role": user.get("staff_role") or get_role_label(user["role"]),
                "employee_id": user["employee_id"],
                "employee_code": user["employee_code"],
                "full_name": user["full_name"] or user["username"],
                "designation": user["designation_class"],
                "profile_photo_path": user["profile_photo_path"]
            }
        }

    @staticmethod
    def authenticate(username_or_email: str, password: str, ip_address: str = None, role: str = None, require_otp: bool = False, channel: str = "auto", remember_me: bool = True) -> dict:
        """Authenticates via username, email, phone, or ID and optionally issues an Email/SMS OTP challenge."""
        if not username_or_email or not password:
            return {"success": False, "message": "Username/Email/Phone and password are required."}

        user, lookup_err = AuthService._find_user(username_or_email, role_hint=role)
        if lookup_err:
            return {"success": False, "message": lookup_err}

        if not user:
            audit_service.log_action("LOGIN_FAILED", details=f"Unknown user: {username_or_email}", ip_address=ip_address)
            return {"success": False, "message": "Invalid username, email, phone, or password."}

        if user["status"] != "active":
            return {"success": False, "message": "Account is disabled. Please contact administrator."}

        if role:
            requested_role = normalize_role(role)
            if requested_role and requested_role != normalize_role(user["role"]):
                audit_service.log_action(
                    "LOGIN_FAILED",
                    user_id=user["id"],
                    username=user["username"],
                    details=f"Role mismatch: selected {requested_role}, actual {user['role']}",
                    ip_address=ip_address
                )
                return {
                    "success": False,
                    "message": f"This account is registered as {get_role_label(user['role'])}. Please select the correct role."
                }

        pwd_valid = verify_password(password, user["password_hash"])
        if not pwd_valid and Config.ALLOW_DEFAULT_STUDENT_PASSWORD and user["role"] == "student_employee":
            allowed_defaults = {
                "Student@123",
                f"{user['username']}@123",
                f"{user['username'].lower()}@123",
                f"{user['username'].upper()}@123"
            }
            if user["employee_code"]:
                allowed_defaults.add(f"{user['employee_code']}@123")
                allowed_defaults.add(f"{user['employee_code'].lower()}@123")
                allowed_defaults.add(f"{user['employee_code'].upper()}@123")
            if password in allowed_defaults:
                pwd_valid = True
                new_h = hash_password(password)
                with db.get_connection() as conn:
                    conn.cursor().execute("UPDATE users SET password_hash = ? WHERE id = ?", (new_h, user["id"]))
                    conn.commit()

        if not pwd_valid:
            audit_service.log_action("LOGIN_FAILED", user_id=user["id"], username=user["username"], details="Incorrect password", ip_address=ip_address)
            return {"success": False, "message": "Invalid username or password."}

        if require_otp:
            otp_res = otp_service.issue_challenge(user, purpose="login", ip_address=ip_address, channel=channel)
            if not otp_res.get("success"):
                return otp_res
            otp_res["otp_required"] = True
            otp_res["username"] = user["username"]
            otp_res["full_name"] = user["full_name"] or user["username"]
            return otp_res

        return AuthService._issue_login_session(user, ip_address=ip_address, remember_me=remember_me)

    @staticmethod
    def verify_login_otp(challenge_id: str, otp_code: str, ip_address: str = None, remember_me: bool = True) -> dict:
        """Verifies a login OTP challenge and completes authentication by issuing a JWT."""
        res = otp_service.verify_challenge(challenge_id, otp_code, purpose="login", consume=True, ip_address=ip_address)
        if not res.get("success"):
            return res
        user = res["user"]
        user_payload = dict(user)
        user_payload["id"] = user["user_id"]
        return AuthService._issue_login_session(user_payload, ip_address=ip_address, remember_me=remember_me)

    @staticmethod
    def resend_login_otp(challenge_id: str, ip_address: str = None, channel: str = None) -> dict:
        return otp_service.resend_challenge(challenge_id, purpose="login", ip_address=ip_address, channel=channel)

    @staticmethod
    def request_password_reset_otp(identifier: str, role: str = None, ip_address: str = None, channel: str = "auto") -> dict:
        """Requests a 6-digit password reset OTP via Email or Phone (SMS) for Admin, Teacher, or Student."""
        if not identifier or not str(identifier).strip():
            return {"success": False, "message": "Please enter your username, email, phone number, or ID."}

        user, lookup_err = AuthService._find_user(identifier, role_hint=role)
        if lookup_err:
            return {"success": False, "message": lookup_err}
        if not user:
            audit_service.log_action(
                "PASSWORD_RESET_OTP_FAILED",
                details=f"Unknown account: {identifier}",
                ip_address=ip_address
            )
            return {"success": False, "message": "No active account found with that username, email, phone, or ID."}

        if user["status"] != "active":
            return {"success": False, "message": "Account is disabled. Please contact administrator."}

        if role:
            requested_role = normalize_role(role)
            if requested_role and requested_role != normalize_role(user["role"]):
                return {
                    "success": False,
                    "message": f"Account found, but it is registered as {get_role_label(user['role'])}. Please select the matching role."
                }

        otp_res = otp_service.issue_challenge(user, purpose="password_reset", ip_address=ip_address, channel=channel)
        if not otp_res.get("success"):
            return otp_res
        otp_res["username"] = user["username"]
        otp_res["full_name"] = user["full_name"] or user["username"]
        return otp_res

    @staticmethod
    def resend_password_reset_otp(challenge_id: str, ip_address: str = None, channel: str = None) -> dict:
        return otp_service.resend_challenge(challenge_id, purpose="password_reset", ip_address=ip_address, channel=channel)

    @staticmethod
    def verify_password_reset_otp(challenge_id: str, otp_code: str, ip_address: str = None) -> dict:
        """Verifies a password reset OTP and returns a short-lived single-use reset token."""
        res = otp_service.verify_challenge(challenge_id, otp_code, purpose="password_reset", consume=False, ip_address=ip_address)
        if not res.get("success"):
            return res

        user = res["user"]
        reset_token = create_token(
            {
                "id": user["user_id"],
                "username": user["username"],
                "role": user["role"],
                "challenge_id": challenge_id,
                "token_type": "password_reset"
            },
            expires_in_seconds=600  # 10 minutes to finish resetting password
        )
        return {
            "success": True,
            "message": "OTP verified successfully. Please set your new password.",
            "reset_token": reset_token,
            "username": user["username"],
            "role": user["role"],
            "role_label": get_role_label(user["role"])
        }

    @staticmethod
    def reset_password_with_token(reset_token: str, new_password: str, confirm_password: str = None, ip_address: str = None) -> dict:
        """Resets user password after validating a verified password_reset token and consumes the challenge."""
        if not reset_token:
            return {"success": False, "message": "Reset session missing. Please verify OTP again."}
        if not new_password or len(new_password) < 6:
            return {"success": False, "message": "New password must be at least 6 characters long."}
        if confirm_password is not None and new_password != confirm_password:
            return {"success": False, "message": "Passwords do not match."}

        payload = decode_token(reset_token)
        if not payload or payload.get("token_type") != "password_reset":
            return {"success": False, "message": "Reset session has expired or is invalid. Please request a new OTP."}

        user_id = payload.get("id")
        username = payload.get("username")
        challenge_id = payload.get("challenge_id")

        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT id, verified, used
                FROM otp_challenges
                WHERE challenge_id = ? AND user_id = ? AND purpose = 'password_reset'
                """,
                (challenge_id, user_id)
            )
            challenge = cur.fetchone()
            if not challenge or not challenge["verified"] or challenge["used"]:
                return {"success": False, "message": "This password reset link/session is no longer valid. Please start again."}

            new_hash = hash_password(new_password)
            cur.execute(
                "UPDATE users SET password_hash = ?, token_version = COALESCE(token_version, 1) + 1 WHERE id = ?",
                (new_hash, user_id),
            )
            cur.execute("UPDATE otp_challenges SET used = 1 WHERE id = ?", (challenge["id"],))
            # Also invalidate any other pending OTPs for this user
            cur.execute("UPDATE otp_challenges SET used = 1 WHERE user_id = ? AND used = 0", (user_id,))
            conn.commit()

        audit_service.log_action(
            "PASSWORD_RESET_OTP",
            user_id=user_id,
            username=username,
            details=f"Password reset completed via OTP ({get_role_label(payload.get('role'))})",
            ip_address=ip_address
        )
        audit_service.create_notification(
            title="Password Updated via OTP",
            message=f"Your account password ({username}) was recently reset using OTP verification.",
            user_id=user_id,
            notif_type="warning"
        )
        return {
            "success": True,
            "message": "Password reset successfully! You can now sign in with your new password."
        }

    @staticmethod
    def get_user_profile(user_id: int) -> dict | None:
        """Fetches full user profile and associated employee records (including phone)."""
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
                SELECT u.id, u.username, u.email, COALESCE(u.phone, e.phone) as phone,
                       u.role, u.staff_role, u.employee_id, u.status, u.created_at, u.last_login,
                       COALESCE(e.full_name, u.full_name, u.username) as full_name,
                       e.employee_code, e.designation_class, e.joining_date,
                       e.profile_photo_path, d.name as department_name
                FROM users u
                LEFT JOIN employees e ON u.employee_id = e.id
                LEFT JOIN departments d ON e.department_id = d.id
                WHERE u.id = ?
            """, (user_id,))
            row = cur.fetchone()
            if not row:
                return None
            return dict(row)

    @staticmethod
    def update_user_contact(user_id: int, email: str = None, phone: str = None) -> dict:
        """Updates a logged-in user's email and phone number for OTP authentication."""
        clean_email = (email or "").strip() or None
        clean_phone = normalize_phone(phone) if phone and str(phone).strip() else None

        if clean_email and "@" not in clean_email:
            return {"success": False, "message": "Please enter a valid email address."}
        if clean_phone and not is_valid_phone(clean_phone):
            return {"success": False, "message": "Please enter a valid phone number (10–15 digits, optional + country code)."}
        if not clean_email and not clean_phone:
            return {"success": False, "message": "Please provide at least an email address or phone number."}

        try:
            with db.get_connection() as conn:
                cur = conn.cursor()
                cur.execute("SELECT username, employee_id FROM users WHERE id = ?", (user_id,))
                user = cur.fetchone()
                if not user:
                    return {"success": False, "message": "User not found."}

                if clean_email:
                    cur.execute("SELECT id FROM users WHERE LOWER(email) = LOWER(?) AND id != ?", (clean_email, user_id))
                    if cur.fetchone():
                        return {"success": False, "message": "This email address is already linked to another account."}

                cur.execute("UPDATE users SET email = ?, phone = ? WHERE id = ?", (clean_email, clean_phone, user_id))
                if user["employee_id"]:
                    cur.execute("UPDATE employees SET email = ?, phone = ? WHERE id = ?", (clean_email, clean_phone, user["employee_id"]))
                conn.commit()
        except Exception as e:
            return {"success": False, "message": f"Failed to update contact details: {str(e)}"}

        audit_service.log_action(
            "CONTACT_UPDATED",
            user_id=user_id,
            username=user["username"],
            details="Updated email/phone for OTP authentication",
        )
        return {
            "success": True,
            "message": "Email and phone number updated successfully!",
            "email": clean_email,
            "phone": clean_phone,
        }

    @staticmethod
    def change_password(user_id: int, current_password: str, new_password: str, remember_me: bool = True) -> dict:
        """Changes user password, revokes all older sessions/devices, and returns a fresh token for this device."""
        if not new_password or len(new_password) < 6:
            return {"success": False, "message": "New password must be at least 6 characters long."}

        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT u.password_hash, u.username, u.email, u.role, u.employee_id,
                       COALESCE(u.token_version, 1) as token_version, e.full_name
                FROM users u
                LEFT JOIN employees e ON u.employee_id = e.id
                WHERE u.id = ?
                """,
                (user_id,),
            )
            user = cur.fetchone()
            if not user or not verify_password(current_password, user["password_hash"]):
                return {"success": False, "message": "Current password is incorrect."}

            new_hash = hash_password(new_password)
            new_tv = int(user["token_version"] or 1) + 1
            cur.execute(
                "UPDATE users SET password_hash = ?, token_version = ? WHERE id = ?",
                (new_hash, new_tv, user_id),
            )
            conn.commit()

        ttl_hours = AuthService._session_ttl_hours(user["role"], remember_me)
        fresh_token = create_token(
            {
                "id": user_id,
                "username": user["username"],
                "email": user["email"],
                "role": user["role"],
                "employee_id": user["employee_id"],
                "full_name": user["full_name"] or user["username"],
                "token_type": "access",
                "tv": new_tv,
                "rem": bool(remember_me),
            },
            expires_in_seconds=ttl_hours * 3600,
        )

        audit_service.log_action(
            "PASSWORD_CHANGED",
            user_id=user_id,
            username=user["username"],
            details="Password updated and older device sessions revoked",
        )
        return {
            "success": True,
            "message": "Password updated successfully. All other devices have been signed out.",
            "token": fresh_token,
            "remember_me": bool(remember_me),
        }

    @staticmethod
    def logout_all_devices(user_id: int, username: str = None, ip_address: str = None) -> dict:
        """Immediately revokes every active JWT token across all phones/browsers for this user."""
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                "UPDATE users SET token_version = COALESCE(token_version, 1) + 1 WHERE id = ?",
                (user_id,),
            )
            conn.commit()
        audit_service.log_action(
            "LOGOUT_ALL_DEVICES",
            user_id=user_id,
            username=username,
            details="User revoked all active sessions across devices",
            ip_address=ip_address,
        )
        return {
            "success": True,
            "message": "Signed out of all devices. Please sign in again to continue.",
        }

    @staticmethod
    def list_users(limit: int = 100, offset: int = 0) -> list:
        """Lists users with their system role, specific staff_role title, email, phone, and status."""
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
                SELECT u.id, u.username, u.email, COALESCE(u.phone, e.phone) as phone,
                       u.role, u.staff_role, u.employee_id, u.status, u.created_at, u.last_login,
                       COALESCE(e.full_name, u.full_name, u.username) as full_name,
                       e.employee_code
                FROM users u
                LEFT JOIN employees e ON u.employee_id = e.id
                ORDER BY u.id ASC LIMIT ? OFFSET ?
            """, (limit, offset))
            return [dict(row) for row in cur.fetchall()]

    @staticmethod
    def create_user(username: str, email: str, password: str, role: str, employee_id: int = None,
                    actor_username: str = None, phone: str = None, staff_role: str = None, full_name: str = None) -> dict:
        """Creates a new administrative, teacher/HR, or student user with an optional specific staff role title."""
        if role not in ('admin', 'teacher_hr', 'student_employee'):
            return {"success": False, "message": "Invalid role specified."}
        if not username or not password:
            return {"success": False, "message": "Username and password are required."}

        clean_email = email.strip() if email and email.strip() else None
        clean_phone = normalize_phone(phone) if phone and str(phone).strip() else None
        clean_name = full_name.strip() if full_name and str(full_name).strip() else None
        clean_staff_role = staff_role.strip()[:60] if staff_role and str(staff_role).strip() else get_role_label(role)

        if clean_email and "@" not in clean_email:
            return {"success": False, "message": "Invalid email address format."}
        if clean_phone and not is_valid_phone(clean_phone):
            return {"success": False, "message": "Invalid phone number (10–15 digits required)."}

        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        pwd_hash = hash_password(password)

        try:
            with db.get_connection() as conn:
                cur = conn.cursor()
                cur.execute("""
                    INSERT INTO users (username, email, phone, password_hash, role, staff_role, full_name, employee_id, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
                """, (username.strip(), clean_email, clean_phone, pwd_hash, role, clean_staff_role, clean_name, employee_id, now_str))
                new_id = cur.lastrowid
                conn.commit()

            audit_service.log_action(
                "USER_CREATED",
                username=actor_username,
                entity_type="user",
                entity_id=str(new_id),
                details=f"Created user {username} ({role} / {clean_staff_role})"
            )
            return {
                "success": True,
                "message": f"User {username} created as {clean_staff_role}.",
                "user_id": new_id,
                "staff_role": clean_staff_role
            }
        except Exception as e:
            return {"success": False, "message": f"Could not create user: {str(e)}"}

    @staticmethod
    def update_user_role(user_id: int, role: str = None, staff_role: str = None,
                         full_name: str = None, status: str = None, actor_username: str = None) -> dict:
        """Allows Admin to assign or update a user's system role, specific Teacher/HR title, or active status."""
        if role is not None and role not in ('admin', 'teacher_hr', 'student_employee'):
            return {"success": False, "message": "Invalid role specified."}
        if status is not None and status not in ('active', 'disabled'):
            return {"success": False, "message": "Invalid status specified."}

        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT id, username, role, staff_role, full_name, status FROM users WHERE id = ?", (user_id,))
            existing = cur.fetchone()
            if not existing:
                return {"success": False, "message": "User account not found."}

            new_role = role if role is not None else existing["role"]
            new_staff_role = staff_role.strip()[:60] if staff_role is not None and str(staff_role).strip() else (existing["staff_role"] or get_role_label(new_role))
            new_name = full_name.strip() if full_name is not None and str(full_name).strip() else existing["full_name"]
            new_status = status if status is not None else existing["status"]

            # Bump token_version if disabled or demoted so stale sessions update promptly
            bump_tv = (new_status != existing["status"]) or (new_role != existing["role"])
            cur.execute(
                """
                UPDATE users
                SET role = ?, staff_role = ?, full_name = ?, status = ?,
                    token_version = COALESCE(token_version, 1) + ?
                WHERE id = ?
                """,
                (new_role, new_staff_role, new_name, new_status, 1 if bump_tv else 0, user_id),
            )
            conn.commit()

        audit_service.log_action(
            "USER_ROLE_UPDATED",
            username=actor_username,
            entity_type="user",
            entity_id=str(user_id),
            details=f"Updated {existing['username']} -> role={new_role}, title={new_staff_role}, status={new_status}",
        )
        return {
            "success": True,
            "message": f"Updated {existing['username']} to {new_staff_role} ({new_role}).",
            "role": new_role,
            "staff_role": new_staff_role,
            "status": new_status,
        }

auth_service = AuthService()

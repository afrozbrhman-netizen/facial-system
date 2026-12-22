from flask import Blueprint, request, jsonify, g
from backend.core.security import login_required, admin_required
from backend.services.auth_service import auth_service
from backend.services.audit_service import audit_service

auth_bp = Blueprint("auth_bp", __name__, url_prefix="/api/auth")

@auth_bp.route("/login", methods=["POST"])
def login():
    data = request.get_json() or {}
    username = data.get("username") or data.get("identifier") or ""
    password = data.get("password", "")
    role = data.get("role") or None
    require_otp = bool(data.get("require_otp", False))
    channel = data.get("channel") or "auto"
    remember_me = bool(data.get("remember_me", True))
    ip_addr = request.remote_addr

    result = auth_service.authenticate(
        username,
        password,
        ip_address=ip_addr,
        role=role,
        require_otp=require_otp,
        channel=channel,
        remember_me=remember_me
    )
    status_code = 200 if result.get("success") else 401
    return jsonify(result), status_code

@auth_bp.route("/login/verify-otp", methods=["POST"])
def verify_login_otp():
    data = request.get_json() or {}
    challenge_id = data.get("challenge_id", "")
    otp = data.get("otp", "")
    remember_me = bool(data.get("remember_me", True))
    result = auth_service.verify_login_otp(
        challenge_id,
        otp,
        ip_address=request.remote_addr,
        remember_me=remember_me
    )
    status_code = 200 if result.get("success") else 401
    return jsonify(result), status_code

@auth_bp.route("/login/resend-otp", methods=["POST"])
def resend_login_otp():
    data = request.get_json() or {}
    challenge_id = data.get("challenge_id", "")
    channel = data.get("channel") or None
    result = auth_service.resend_login_otp(challenge_id, ip_address=request.remote_addr, channel=channel)
    status_code = 200 if result.get("success") else (429 if result.get("retry_after") else 400)
    return jsonify(result), status_code

@auth_bp.route("/forgot-password/request-otp", methods=["POST"])
def forgot_password_request_otp():
    data = request.get_json() or {}
    identifier = data.get("identifier") or data.get("username") or data.get("email") or data.get("phone") or ""
    role = data.get("role") or None
    channel = data.get("channel") or "auto"
    result = auth_service.request_password_reset_otp(identifier, role=role, ip_address=request.remote_addr, channel=channel)
    status_code = 200 if result.get("success") else 400
    return jsonify(result), status_code

@auth_bp.route("/forgot-password/resend-otp", methods=["POST"])
def forgot_password_resend_otp():
    data = request.get_json() or {}
    challenge_id = data.get("challenge_id", "")
    channel = data.get("channel") or None
    result = auth_service.resend_password_reset_otp(challenge_id, ip_address=request.remote_addr, channel=channel)
    status_code = 200 if result.get("success") else (429 if result.get("retry_after") else 400)
    return jsonify(result), status_code

@auth_bp.route("/forgot-password/verify-otp", methods=["POST"])
def forgot_password_verify_otp():
    data = request.get_json() or {}
    challenge_id = data.get("challenge_id", "")
    otp = data.get("otp", "")
    result = auth_service.verify_password_reset_otp(challenge_id, otp, ip_address=request.remote_addr)
    status_code = 200 if result.get("success") else 400
    return jsonify(result), status_code

@auth_bp.route("/forgot-password/reset", methods=["POST"])
def forgot_password_reset():
    data = request.get_json() or {}
    reset_token = data.get("reset_token", "")
    new_password = data.get("new_password", "")
    confirm_password = data.get("confirm_password")
    result = auth_service.reset_password_with_token(
        reset_token,
        new_password,
        confirm_password=confirm_password,
        ip_address=request.remote_addr
    )
    status_code = 200 if result.get("success") else 400
    return jsonify(result), status_code

@auth_bp.route("/me", methods=["GET"])
@login_required
def get_me():
    user = auth_service.get_user_profile(g.current_user["id"])
    if not user:
        return jsonify({"success": False, "message": "User not found."}), 404
    # Do not expose password hash
    user.pop("password_hash", None)
    return jsonify({"success": True, "user": user})

@auth_bp.route("/me/contact", methods=["PUT"])
@login_required
def update_my_contact():
    data = request.get_json() or {}
    result = auth_service.update_user_contact(
        g.current_user["id"],
        email=data.get("email"),
        phone=data.get("phone"),
    )
    status_code = 200 if result.get("success") else 400
    return jsonify(result), status_code

@auth_bp.route("/change-password", methods=["POST"])
@login_required
def change_password():
    data = request.get_json() or {}
    curr_pwd = data.get("current_password", "")
    new_pwd = data.get("new_password", "")
    remember_me = bool(g.current_user.get("rem", True))

    result = auth_service.change_password(g.current_user["id"], curr_pwd, new_pwd, remember_me=remember_me)
    status_code = 200 if result.get("success") else 400
    return jsonify(result), status_code

@auth_bp.route("/users", methods=["GET"])
@admin_required
def get_users():
    limit = int(request.args.get("limit", 100))
    offset = int(request.args.get("offset", 0))
    users = auth_service.list_users(limit, offset)
    return jsonify({"success": True, "users": users})

@auth_bp.route("/users", methods=["POST"])
@admin_required
def create_user():
    data = request.get_json() or {}
    username = data.get("username")
    email = data.get("email")
    phone = data.get("phone")
    password = data.get("password")
    role = data.get("role")
    staff_role = data.get("staff_role")
    full_name = data.get("full_name")
    employee_id = data.get("employee_id")

    result = auth_service.create_user(
        username=username,
        email=email,
        phone=phone,
        password=password,
        role=role,
        staff_role=staff_role,
        full_name=full_name,
        employee_id=employee_id,
        actor_username=g.current_user.get("username")
    )
    status_code = 201 if result.get("success") else 400
    return jsonify(result), status_code

@auth_bp.route("/users/<int:user_id>/role", methods=["PUT"])
@admin_required
def update_user_role(user_id):
    data = request.get_json() or {}
    result = auth_service.update_user_role(
        user_id=user_id,
        role=data.get("role"),
        staff_role=data.get("staff_role"),
        full_name=data.get("full_name"),
        status=data.get("status"),
        actor_username=g.current_user.get("username"),
    )
    status_code = 200 if result.get("success") else 400
    return jsonify(result), status_code

@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    audit_service.log_action("LOGOUT", user_id=g.current_user["id"], username=g.current_user["username"])
    return jsonify({"success": True, "message": "Logged out successfully."})

@auth_bp.route("/logout-all", methods=["POST"])
@login_required
def logout_all():
    result = auth_service.logout_all_devices(
        g.current_user["id"],
        username=g.current_user.get("username"),
        ip_address=request.remote_addr,
    )
    return jsonify(result), 200

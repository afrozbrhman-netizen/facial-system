from flask import Blueprint, request, jsonify, g
import datetime
from backend.core.config import Config
from backend.core.security import login_required, admin_required
from backend.models.database import db
from backend.services.attendance_service import attendance_service
from backend.services.audit_service import audit_service
from backend.services.email_service import email_service
from backend.services.sms_service import sms_service

settings_bp = Blueprint("settings_bp", __name__, url_prefix="/api/settings")

@settings_bp.route("/rules", methods=["GET"])
@login_required
def get_rules():
    rule = attendance_service.get_active_rule()
    return jsonify({"success": True, "rule": rule})

@settings_bp.route("/rules", methods=["PUT"])
@admin_required
def update_rules():
    data = request.get_json() or {}
    rule_name = data.get("rule_name", "Standard Shift")
    work_start_time = data.get("work_start_time", "09:00 AM")
    late_threshold_time = data.get("late_threshold_time", "09:15 AM")
    work_end_time = data.get("work_end_time", "05:00 PM")
    min_pct = float(data.get("min_attendance_percent", 75.0))
    geofence_enabled = 1 if data.get("geofence_enabled") else 0
    geofence_lat = data.get("geofence_lat")
    geofence_lng = data.get("geofence_lng")
    geofence_lat = float(geofence_lat) if geofence_lat not in (None, "") else None
    geofence_lng = float(geofence_lng) if geofence_lng not in (None, "") else None
    geofence_radius = int(data.get("geofence_radius_meters") or 200)
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    with db.get_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id FROM attendance_rules WHERE is_active = 1 LIMIT 1")
        row = cur.fetchone()
        if row:
            cur.execute("""
                UPDATE attendance_rules
                SET rule_name = ?, work_start_time = ?, late_threshold_time = ?,
                    work_end_time = ?, min_attendance_percent = ?,
                    geofence_enabled = ?, geofence_lat = ?, geofence_lng = ?, geofence_radius_meters = ?,
                    updated_at = ?
                WHERE id = ?
            """, (rule_name, work_start_time, late_threshold_time, work_end_time, min_pct,
                  geofence_enabled, geofence_lat, geofence_lng, geofence_radius, now_str, row["id"]))
        else:
            cur.execute("""
                INSERT INTO attendance_rules (
                    rule_name, work_start_time, late_threshold_time, work_end_time, min_attendance_percent,
                    geofence_enabled, geofence_lat, geofence_lng, geofence_radius_meters, is_active, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """, (rule_name, work_start_time, late_threshold_time, work_end_time, min_pct,
                  geofence_enabled, geofence_lat, geofence_lng, geofence_radius, now_str))
        conn.commit()

    audit_service.log_action(
        "UPDATE_RULES",
        username=g.current_user.get("username"),
        details=f"Rules updated: Late {late_threshold_time}, Min {min_pct}%, Geofence {'ON' if geofence_enabled else 'OFF'} ({geofence_radius}m)"
    )
    return jsonify({"success": True, "message": "Attendance & geofencing rules updated successfully."})

@settings_bp.route("/smtp", methods=["GET"])
@admin_required
def get_smtp_settings():
    return jsonify({"success": True, "smtp": email_service.get_public_status()})

@settings_bp.route("/smtp", methods=["PUT"])
@admin_required
def update_smtp_settings():
    data = request.get_json() or {}
    res = email_service.save_config(data, actor=g.current_user.get("username", "Admin"))
    return jsonify(res), (200 if res.get("success") else 400)

@settings_bp.route("/smtp/test", methods=["POST"])
@admin_required
def test_smtp_settings():
    data = request.get_json() or {}
    to_email = str(data.get("to_email", "")).strip()
    if not to_email or "@" not in to_email:
        return jsonify({"success": False, "message": "Please enter a valid test recipient email."}), 400
    ok, info = email_service.send_email(
        to_email,
        subject="Attendance Studio 2.0 - SMTP Test Email",
        plain_body="Your SMTP configuration is working properly! OTP emails and attendance alerts are now active.",
    )
    if ok:
        return jsonify({"success": True, "message": f"Test email sent successfully to {to_email}!"})
    return jsonify({"success": False, "message": f"Failed to send test email: {info}"}), 400

@settings_bp.route("/sms", methods=["GET"])
@admin_required
def get_sms_settings():
    return jsonify({"success": True, "sms": sms_service.get_public_status()})

@settings_bp.route("/sms", methods=["PUT"])
@admin_required
def update_sms_settings():
    data = request.get_json() or {}
    res = sms_service.save_config(data, actor=g.current_user.get("username", "Admin"))
    return jsonify(res), (200 if res.get("success") else 400)

@settings_bp.route("/sms/test", methods=["POST"])
@admin_required
def test_sms_settings():
    data = request.get_json() or {}
    to_phone = str(data.get("to_phone", "")).strip()
    if not to_phone:
        return jsonify({"success": False, "message": "Please enter a recipient phone number."}), 400
    ok, info = sms_service.send_sms(to_phone, "Attendance Studio 2.0 test SMS: Phone OTP delivery is active!")
    if ok:
        return jsonify({"success": True, "message": f"Test SMS sent successfully to {to_phone}!"})
    return jsonify({"success": False, "message": f"Failed to send test SMS: {info}"}), 400

@settings_bp.route("/security-status", methods=["GET"])
@admin_required
def get_security_status():
    smtp = email_service.get_public_status()
    sms = sms_service.get_public_status()
    return jsonify({
        "success": True,
        "security": {
            "database_backend": Config.DB_BACKEND,
            "database_url_configured": bool(Config.DATABASE_URL),
            "smtp_configured": smtp["configured"],
            "smtp_source": smtp["source"],
            "sms_configured": sms["configured"],
            "sms_source": sms["source"],
            "otp_demo_mode": smtp["otp_demo_mode"],
            "allow_default_student_password": Config.ALLOW_DEFAULT_STUDENT_PASSWORD,
        }
    })

@settings_bp.route("/departments", methods=["GET"])
@login_required
def get_departments():
    with db.get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT d.*, COUNT(e.id) as employee_count
            FROM departments d
            LEFT JOIN employees e ON d.id = e.department_id
            GROUP BY d.id
            ORDER BY d.name ASC
        """)
        depts = [dict(r) for r in cur.fetchall()]
    return jsonify({"success": True, "departments": depts})

@settings_bp.route("/departments", methods=["POST"])
@admin_required
def add_department():
    data = request.get_json() or {}
    name = str(data.get("name", "")).strip()
    code = str(data.get("code", "")).strip().upper()
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if not name:
        return jsonify({"success": False, "message": "Department name is required."}), 400

    try:
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("INSERT INTO departments (name, code, created_at) VALUES (?, ?, ?)", (name, code or None, now_str))
            dept_id = cur.lastrowid
            conn.commit()
        audit_service.log_action("CREATE_DEPARTMENT", username=g.current_user.get("username"), details=f"Created department {name} ({code})")
        return jsonify({"success": True, "message": f"Department '{name}' created.", "department_id": dept_id}), 201
    except Exception as e:
        return jsonify({"success": False, "message": f"Could not create department: {str(e)}"}), 400

@settings_bp.route("/departments/<int:dept_id>", methods=["DELETE"])
@admin_required
def delete_department(dept_id):
    with db.get_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT name FROM departments WHERE id = ?", (dept_id,))
        dept = cur.fetchone()
        if not dept:
            return jsonify({"success": False, "message": "Department not found."}), 404

        cur.execute("DELETE FROM departments WHERE id = ?", (dept_id,))
        conn.commit()

    audit_service.log_action("DELETE_DEPARTMENT", username=g.current_user.get("username"), details=f"Deleted department {dept['name']}")
    return jsonify({"success": True, "message": f"Department '{dept['name']}' deleted."})

@settings_bp.route("/audit-logs", methods=["GET"])
@admin_required
def get_audit_logs():
    limit = int(request.args.get("limit", 100))
    offset = int(request.args.get("offset", 0))
    action_filter = request.args.get("action")
    search = request.args.get("search")

    logs = audit_service.get_logs(limit=limit, offset=offset, action_filter=action_filter, search=search)
    return jsonify({"success": True, "logs": logs})

@settings_bp.route("/notifications", methods=["GET"])
@login_required
def get_notifications():
    user_id = g.current_user.get("id")
    notifs = audit_service.get_notifications(user_id=user_id)
    return jsonify({"success": True, "notifications": notifs})

@settings_bp.route("/notifications/read-all", methods=["POST"])
@login_required
def mark_read():
    user_id = g.current_user.get("id")
    audit_service.mark_all_read(user_id=user_id)
    return jsonify({"success": True, "message": "Notifications marked as read."})

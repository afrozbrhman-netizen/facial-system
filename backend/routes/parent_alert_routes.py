from flask import Blueprint, request, jsonify, g
from backend.core.security import teacher_or_admin_required
from backend.models.database import db
from backend.services.parent_alert_service import parent_alert_service

parent_alert_bp = Blueprint("parent_alert_bp", __name__, url_prefix="/api/parent-alerts")


@parent_alert_bp.route("/absent", methods=["GET"])
@teacher_or_admin_required
def preview_absent():
    target_date = request.args.get("date") or None
    data = parent_alert_service.get_absent_students_preview(target_date)
    return jsonify({"success": True, **data})


@parent_alert_bp.route("/send-absent", methods=["POST"])
@teacher_or_admin_required
def send_absent_bulk():
    data = request.get_json() or {}
    target_date = data.get("date") or None
    force = bool(data.get("force", False))
    actor = g.current_user.get("username", "Admin")
    res = parent_alert_service.notify_absent_students_for_date(target_date, actor=actor, force=force)
    return jsonify(res)


@parent_alert_bp.route("/send-one", methods=["POST"])
@teacher_or_admin_required
def send_absent_one():
    data = request.get_json() or {}
    emp_id = data.get("employee_id")
    if not emp_id:
        return jsonify({"success": False, "message": "employee_id is required."}), 400
    target_date = data.get("date") or None
    force = bool(data.get("force", True))
    actor = g.current_user.get("username", "Admin")

    with db.get_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM employees WHERE id = ?", (int(emp_id),))
        emp = cur.fetchone()
    if not emp:
        return jsonify({"success": False, "message": "Student/Employee not found."}), 404

    res = parent_alert_service.send_absent_alert_for_employee(
        dict(emp),
        alert_date=target_date,
        subject=data.get("subject"),
        actor=actor,
        force=force,
    )
    return jsonify(res), (200 if res.get("success") else 400)


@parent_alert_bp.route("/logs", methods=["GET"])
@teacher_or_admin_required
def list_logs():
    limit = int(request.args.get("limit", 100))
    alert_date = request.args.get("date") or None
    logs = parent_alert_service.list_alert_logs(limit=limit, alert_date=alert_date)
    return jsonify({"success": True, "logs": logs})

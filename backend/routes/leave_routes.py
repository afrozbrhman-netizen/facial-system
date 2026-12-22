from flask import Blueprint, request, jsonify, g
from backend.core.security import login_required, admin_required
from backend.services.leave_service import leave_service

leave_bp = Blueprint("leave_bp", __name__, url_prefix="/api")

# ------------------------------------------------------------------
# LEAVE MANAGEMENT
# ------------------------------------------------------------------
@leave_bp.route("/leaves", methods=["GET"])
@login_required
def list_leaves():
    user = g.current_user
    status_filter = request.args.get("status") or None
    role_filter = request.args.get("role_type") or None
    search = request.args.get("search") or None
    if user.get("role") == "admin":
        emp_id = request.args.get("employee_id", type=int)
        leaves = leave_service.list_leaves(
            employee_id=emp_id,
            status=status_filter,
            role_filter=role_filter,
            search=search,
        )
    else:
        emp_id = user.get("employee_id")
        if not emp_id and user.get("role") == "teacher_hr":
            emp_id = leave_service.ensure_employee_profile_for_user(user.get("id"))
        if not emp_id:
            return jsonify({"success": True, "leaves": []})
        leaves = leave_service.list_leaves(employee_id=emp_id, status=status_filter)
    return jsonify({"success": True, "leaves": leaves})


@leave_bp.route("/leaves/applicants", methods=["GET"])
@admin_required
def list_leave_applicants():
    return jsonify({"success": True, "applicants": leave_service.list_applicants()})


@leave_bp.route("/leaves", methods=["POST"])
@login_required
def apply_leave():
    user = g.current_user
    data = request.get_json() or {}
    is_admin = user.get("role") == "admin"

    if is_admin and (data.get("employee_id") or data.get("user_id")):
        if data.get("employee_id"):
            emp_id = int(data["employee_id"])
        else:
            emp_id = leave_service.ensure_employee_profile_for_user(int(data["user_id"]))
    else:
        emp_id = user.get("employee_id")
        if not emp_id and user.get("role") in ("teacher_hr", "admin"):
            emp_id = leave_service.ensure_employee_profile_for_user(user.get("id"))

    if not emp_id:
        return jsonify({"success": False, "message": "No employee/student profile linked to this account."}), 400

    auto_approve = bool(is_admin and data.get("auto_approve", False))
    res = leave_service.apply_leave(
        employee_id=emp_id,
        start_date=data.get("start_date", ""),
        end_date=data.get("end_date", ""),
        leave_type=data.get("leave_type", "Casual"),
        reason=data.get("reason", ""),
        actor=user.get("username", ""),
        auto_approve=auto_approve,
        approved_by=user.get("username", "Admin") if auto_approve else None,
    )
    return jsonify(res), (201 if res.get("success") else 400)


@leave_bp.route("/leaves/<int:leave_id>/review", methods=["PUT"])
@admin_required
def review_leave(leave_id):
    data = request.get_json() or {}
    decision = str(data.get("decision", "")).strip().title()
    reviewer = g.current_user.get("username", "Admin")
    res = leave_service.review_leave(leave_id, decision, reviewer=reviewer)
    return jsonify(res), (200 if res.get("success") else 400)


@leave_bp.route("/leaves/<int:leave_id>", methods=["DELETE"])
@login_required
def delete_leave(leave_id):
    user = g.current_user
    is_admin = user.get("role") == "admin"
    res = leave_service.delete_leave(
        leave_id,
        user_id=user.get("id"),
        is_admin_or_teacher=is_admin,
        actor=user.get("username", ""),
    )
    return jsonify(res), (200 if res.get("success") else 400)


# ------------------------------------------------------------------
# HOLIDAY CALENDAR
# ------------------------------------------------------------------
@leave_bp.route("/holidays", methods=["GET"])
@login_required
def list_holidays():
    return jsonify({"success": True, "holidays": leave_service.list_holidays()})


@leave_bp.route("/holidays", methods=["POST"])
@admin_required
def add_holiday():
    data = request.get_json() or {}
    res = leave_service.add_holiday(
        holiday_date=data.get("holiday_date", ""),
        name=data.get("name", ""),
        description=data.get("description", ""),
        actor=g.current_user.get("username", "Admin"),
    )
    return jsonify(res), (201 if res.get("success") else 400)


@leave_bp.route("/holidays/<int:holiday_id>", methods=["DELETE"])
@admin_required
def delete_holiday(holiday_id):
    res = leave_service.delete_holiday(holiday_id, actor=g.current_user.get("username", "Admin"))
    return jsonify(res), (200 if res.get("success") else 404)


# ------------------------------------------------------------------
# CLASS TIMETABLE & SUBJECT AUTO-SELECT
# ------------------------------------------------------------------
@leave_bp.route("/timetable", methods=["GET"])
@login_required
def list_timetable():
    return jsonify({"success": True, "timetable": leave_service.list_timetable()})


@leave_bp.route("/timetable/current", methods=["GET"])
@login_required
def get_current_class():
    slot = leave_service.get_current_class()
    return jsonify({"success": True, "current_class": slot})


@leave_bp.route("/timetable", methods=["POST"])
@admin_required
def add_timetable():
    data = request.get_json() or {}
    res = leave_service.add_timetable_slot(data, actor=g.current_user.get("username", "Admin"))
    return jsonify(res), (201 if res.get("success") else 400)


@leave_bp.route("/timetable/<int:slot_id>", methods=["DELETE"])
@admin_required
def delete_timetable(slot_id):
    res = leave_service.delete_timetable_slot(slot_id, actor=g.current_user.get("username", "Admin"))
    return jsonify(res), (200 if res.get("success") else 404)

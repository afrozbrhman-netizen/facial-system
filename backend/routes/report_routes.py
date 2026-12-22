from flask import Blueprint, request, jsonify, Response, g
from backend.core.security import login_required, teacher_or_admin_required
from backend.services.report_service import report_service
from backend.services.attendance_service import attendance_service
from backend.services.pdf_service import build_attendance_pdf

report_bp = Blueprint("report_bp", __name__, url_prefix="/api/reports")

@report_bp.route("/summary", methods=["GET"])
@login_required
def get_summary():
    """Returns aggregated metrics and chart dataset for dashboard visualization."""
    data = report_service.get_dashboard_summary()
    return jsonify({"success": True, "summary": data})

@report_bp.route("/my-summary", methods=["GET"])
@login_required
def get_my_summary():
    """Returns personal overall attendance metrics & multi-chart datasets for the logged-in student/user."""
    user = g.current_user
    emp_code = user.get("employee_code") or user.get("username")
    if user.get("role") in ("admin", "teacher_hr") and request.args.get("employee_code"):
        emp_code = request.args.get("employee_code")
        data = report_service.get_student_overall_summary(employee_code=emp_code, employee_id=None)
    else:
        data = report_service.get_student_overall_summary(employee_code=emp_code, employee_id=user.get("employee_id"))
    return jsonify({"success": True, "summary": data})

@report_bp.route("/low-attendance", methods=["GET"])
@teacher_or_admin_required
def get_low_attendance():
    """Returns employees/students flagged with attendance below required minimum percentage."""
    threshold = request.args.get("threshold", default=75.0, type=float)
    data = report_service.get_low_attendance_employees(threshold_pct=threshold)
    return jsonify({"success": True, "low_attendance": data})

@report_bp.route("/calendar", methods=["GET"])
@login_required
def get_calendar():
    """Returns monthly attendance heatmap data (students restricted to their own calendar)."""
    month = request.args.get("month")
    user = g.current_user
    if user.get("role") == "student_employee":
        employee_code = user.get("employee_code") or user.get("username")
    else:
        employee_code = request.args.get("employee_code") or None
    data = report_service.get_calendar_heatmap(month_str=month, employee_code=employee_code)
    return jsonify({"success": True, "calendar": data})

@report_bp.route("/my-pdf", methods=["GET"])
@login_required
def export_my_pdf():
    """Allows any logged-in user to download their own personal PDF attendance summary."""
    user = g.current_user
    emp_code = user.get("employee_code") or user.get("username")
    records = attendance_service.get_student_attendance_records(emp_code, limit=200)
    month = request.args.get("month")
    cal = report_service.get_calendar_heatmap(month_str=month, employee_code=emp_code)
    c_sum = cal["summary"]
    rows = [
        [
            r.get("date") or "",
            r.get("check_in_time") or r.get("time") or "",
            r.get("check_out_time") or "N/A",
            r.get("status") or "",
            r.get("shift_status") or "On-Time",
            r.get("subject") or "General",
        ]
        for r in records
    ]
    pdf_bytes = build_attendance_pdf(
        title=f"Personal Attendance Summary - {user.get('full_name') or emp_code}",
        subtitle=f"ID: {emp_code}  |  Month Overview: {cal['month_label']}",
        summary_items=[
            ("Present (Month)", str(c_sum["present"] + c_sum["late"])),
            ("Late (Month)", str(c_sum["late"])),
            ("Approved Leave", str(c_sum["leave"])),
            ("Holidays", str(c_sum["holiday"])),
        ],
        headers=["Date", "Check-In", "Check-Out", "Status", "Shift", "Subject"],
        rows=rows,
    )
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=attendance_{emp_code}.pdf"}
    )

@report_bp.route("/send-low-attendance-alerts", methods=["POST"])
@teacher_or_admin_required
def send_low_alerts():
    data = request.get_json() or {}
    threshold = float(data.get("threshold", 75.0))
    actor = g.current_user.get("username", "Admin")
    res = report_service.send_low_attendance_alerts(threshold_pct=threshold, actor=actor)
    return jsonify(res)

@report_bp.route("/send-daily-report", methods=["POST"])
@teacher_or_admin_required
def send_daily_report():
    data = request.get_json() or {}
    recipients_raw = data.get("recipients", "")
    if isinstance(recipients_raw, str):
        recipients = [x.strip() for x in recipients_raw.split(",") if x.strip()]
    else:
        recipients = list(recipients_raw)
    report_type = data.get("type", "daily")
    export_format = data.get("format", "pdf")
    actor = g.current_user.get("username", "Admin")
    res = report_service.send_report_email(recipients, report_type=report_type, export_format=export_format, actor=actor)
    return jsonify(res), (200 if res.get("success") else 400)

@report_bp.route("/export", methods=["GET"])
@teacher_or_admin_required
def export_report():
    """Generates downloadable Excel (.xlsx), CSV, PDF, or Printable HTML file."""
    report_type = request.args.get("type", "daily") # daily, monthly, low_attendance
    export_format = request.args.get("format", "excel").lower() # excel, csv, pdf, html
    date_from = request.args.get("date_from")
    date_to = request.args.get("date_to")
    dept_id = request.args.get("department_id", type=int)

    file_bytes, mime_type, filename = report_service.generate_export(
        report_type=report_type,
        export_format=export_format,
        date_from=date_from,
        date_to=date_to,
        department_id=dept_id
    )

    return Response(
        file_bytes,
        mimetype=mime_type,
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )

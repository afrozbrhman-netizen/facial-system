import io
import calendar
import datetime
import pandas as pd
from backend.models.database import db
from backend.services.attendance_service import attendance_service
from backend.services.audit_service import audit_service
from backend.services.email_service import email_service
from backend.services.leave_service import leave_service, _parse_iso_date
from backend.services.pdf_service import build_attendance_pdf

class ReportService:
    """Analytics, Calendar Heatmap, Alerts, and Multi-Format Report Exporter (Excel, CSV, PDF, HTML)."""

    @staticmethod
    def get_dashboard_summary() -> dict:
        """Computes executive metrics for dashboard display."""
        now = datetime.datetime.now()
        date_dmy = now.strftime("%d-%m-%Y")
        date_iso = now.strftime("%Y-%m-%d")

        rule = attendance_service.get_active_rule()
        min_pct = rule.get("min_attendance_percent", 75.0)

        with db.get_connection() as conn:
            cur = conn.cursor()

            # Total active staff / students
            cur.execute("SELECT COUNT(*) FROM employees WHERE status = 'active'")
            total_employees = cur.fetchone()[0] or 0

            # Today's attendance records
            cur.execute("""
                SELECT COUNT(DISTINCT student_id) FROM attendance
                WHERE (date = ? OR date = ?) AND status = 'Present'
            """, (date_dmy, date_iso))
            present_today = cur.fetchone()[0] or 0

            # Late arrivals today
            cur.execute("""
                SELECT COUNT(*) FROM attendance
                WHERE (date = ? OR date = ?) AND shift_status = 'Late'
            """, (date_dmy, date_iso))
            late_today = cur.fetchone()[0] or 0

            # Today's attendance percentage
            attendance_pct = round((present_today / total_employees * 100), 1) if total_employees > 0 else 0.0

            # Past 7 days attendance trend
            trend_dates = []
            trend_present = []
            trend_late = []

            for i in range(6, -1, -1):
                day = now - datetime.timedelta(days=i)
                d_dmy = day.strftime("%d-%m-%Y")
                d_iso = day.strftime("%Y-%m-%d")
                label = day.strftime("%a %d")

                cur.execute("""
                    SELECT COUNT(DISTINCT student_id),
                           SUM(CASE WHEN shift_status = 'Late' THEN 1 ELSE 0 END)
                    FROM attendance
                    WHERE (date = ? OR date = ?) AND status = 'Present'
                """, (d_dmy, d_iso))
                row = cur.fetchone()
                p_cnt = row[0] or 0
                l_cnt = row[1] or 0

                trend_dates.append(label)
                trend_present.append(p_cnt)
                trend_late.append(l_cnt)

            # Department breakdown
            cur.execute("""
                SELECT COALESCE(d.name, 'General') as dept_name, COUNT(a.id) as att_count
                FROM attendance a
                JOIN employees e ON a.student_id = e.employee_code
                LEFT JOIN departments d ON e.department_id = d.id
                WHERE a.date = ? OR a.date = ?
                GROUP BY d.name
            """, (date_dmy, date_iso))
            dept_breakdown = [dict(r) for r in cur.fetchall()]

            # Low attendance warning count
            low_att_list = ReportService.get_low_attendance_employees(threshold_pct=min_pct)
            low_attendance_count = len(low_att_list)

        return {
            "total_employees": total_employees,
            "present_today": present_today,
            "late_today": late_today,
            "attendance_percentage": attendance_pct,
            "low_attendance_count": low_attendance_count,
            "min_required_percentage": min_pct,
            "trend": {
                "labels": trend_dates,
                "present": trend_present,
                "late": trend_late
            },
            "department_breakdown": dept_breakdown
        }

    @staticmethod
    def get_low_attendance_employees(threshold_pct: float = 75.0) -> list:
        """Identifies enrolled individuals below policy threshold, excluding holidays & approved leaves."""
        holidays_map = leave_service.get_holiday_dates_map()
        leaves_map = leave_service.get_approved_leave_dates_map()

        with db.get_connection() as conn:
            cur = conn.cursor()

            # Collect distinct attendance dates in system, excluding holidays
            cur.execute("SELECT DISTINCT date FROM attendance")
            all_session_dates = set()
            for r in cur.fetchall():
                d_obj = _parse_iso_date(r["date"])
                if d_obj:
                    d_iso = d_obj.strftime("%Y-%m-%d")
                    if d_iso not in holidays_map:
                        all_session_dates.add(d_iso)

            cur.execute("""
                SELECT e.id, e.employee_code, e.full_name, e.email, e.phone,
                       d.name as department_name, e.designation_class
                FROM employees e
                LEFT JOIN departments d ON e.department_id = d.id
                WHERE e.status = 'active'
            """)
            employees = cur.fetchall()

            # Map employee_code -> set of present ISO dates
            present_map = {}
            cur.execute("SELECT student_id, date FROM attendance WHERE status = 'Present'")
            for r in cur.fetchall():
                d_obj = _parse_iso_date(r["date"])
                if d_obj:
                    present_map.setdefault(str(r["student_id"]), set()).add(d_obj.strftime("%Y-%m-%d"))

            low_list = []
            for r in employees:
                emp_id = r["id"]
                emp_code = str(r["employee_code"])
                emp_leaves = leaves_map.get(emp_id, set())
                emp_present = present_map.get(emp_code, set()) - set(holidays_map.keys())

                # Effective required sessions excludes approved leave days
                effective_sessions = all_session_dates - emp_leaves
                total_sessions = len(effective_sessions) if effective_sessions else max(len(all_session_dates), 1)
                attended_sessions = len(emp_present & effective_sessions) if effective_sessions else len(emp_present)
                pct = round(min(100.0, (attended_sessions / total_sessions * 100)), 1) if total_sessions > 0 else 0.0
                if pct < threshold_pct:
                    low_list.append({
                        "employee_id": emp_id,
                        "employee_code": emp_code,
                        "full_name": r["full_name"],
                        "email": r["email"],
                        "department": r["department_name"] or "General",
                        "designation": r["designation_class"],
                        "attended_sessions": attended_sessions,
                        "approved_leave_days": len(emp_leaves & all_session_dates),
                        "total_sessions": total_sessions,
                        "percentage": pct
                    })
            return sorted(low_list, key=lambda x: x["percentage"])

    @staticmethod
    def get_student_overall_summary(employee_code: str, employee_id: int = None) -> dict:
        """Computes overall attendance %, breakdown slices, 6-month trend, and subject chart data for a student/staff member."""
        rule = attendance_service.get_active_rule()
        min_pct = float(rule.get("min_attendance_percent", 75.0))
        holidays_map = leave_service.get_holiday_dates_map()
        leaves_map = leave_service.get_approved_leave_dates_map()

        emp_code = str(employee_code or "").strip()
        profile = {"full_name": emp_code, "employee_code": emp_code, "department_name": "General", "designation_class": "Student"}

        with db.get_connection() as conn:
            cur = conn.cursor()
            if employee_id:
                cur.execute(
                    """
                    SELECT e.id, e.employee_code, e.full_name, e.designation_class, d.name as department_name
                    FROM employees e
                    LEFT JOIN departments d ON e.department_id = d.id
                    WHERE e.id = ?
                    """,
                    (employee_id,),
                )
            else:
                cur.execute(
                    """
                    SELECT e.id, e.employee_code, e.full_name, e.designation_class, d.name as department_name
                    FROM employees e
                    LEFT JOIN departments d ON e.department_id = d.id
                    WHERE LOWER(e.employee_code) = LOWER(?)
                    """,
                    (emp_code,),
                )
            emp_row = cur.fetchone()
            if emp_row:
                employee_id = emp_row["id"]
                emp_code = str(emp_row["employee_code"])
                profile = {
                    "full_name": emp_row["full_name"] or emp_code,
                    "employee_code": emp_code,
                    "department_name": emp_row["department_name"] or "General",
                    "designation_class": emp_row["designation_class"] or "Student",
                }

            # All active institutional session dates (excluding holidays)
            cur.execute("SELECT DISTINCT date FROM attendance")
            all_session_dates = set()
            for r in cur.fetchall():
                d_obj = _parse_iso_date(r["date"])
                if d_obj:
                    d_iso = d_obj.strftime("%Y-%m-%d")
                    if d_iso not in holidays_map:
                        all_session_dates.add(d_iso)

            # This student's attendance rows
            cur.execute(
                """
                SELECT date, status, shift_status, subject, check_in_time, check_out_time, time
                FROM attendance
                WHERE LOWER(student_id) = LOWER(?)
                ORDER BY id DESC
                """,
                (emp_code,),
            )
            my_rows = [dict(r) for r in cur.fetchall()]

        emp_leaves = leaves_map.get(employee_id, set()) if employee_id else set()
        present_by_day = {}
        subject_counts = {}
        for r in my_rows:
            d_obj = _parse_iso_date(r.get("date"))
            if not d_obj:
                continue
            d_iso = d_obj.strftime("%Y-%m-%d")
            if d_iso in holidays_map:
                continue
            if r.get("status") == "Present":
                is_late = (r.get("shift_status") or "").lower() == "late"
                if d_iso not in present_by_day or not is_late:
                    present_by_day[d_iso] = "Late" if is_late else "On-Time"
                subj = (r.get("subject") or "").strip() or "General"
                if subj not in subject_counts:
                    subject_counts[subj] = {"present": 0, "late": 0}
                if is_late:
                    subject_counts[subj]["late"] += 1
                else:
                    subject_counts[subj]["present"] += 1

        effective_sessions = all_session_dates - emp_leaves
        attended_days_set = set(present_by_day.keys()) & effective_sessions if effective_sessions else set(present_by_day.keys())
        total_working_days = len(effective_sessions) if effective_sessions else len(attended_days_set)
        on_time_days = sum(1 for d in attended_days_set if present_by_day.get(d) != "Late")
        late_days = sum(1 for d in attended_days_set if present_by_day.get(d) == "Late")
        attended_days = on_time_days + late_days
        leave_days = len(emp_leaves & all_session_dates)
        absent_days = max(0, total_working_days - attended_days)
        overall_pct = round(min(100.0, (attended_days / total_working_days * 100)), 1) if total_working_days > 0 else 0.0

        # 6-month trend ending this month
        today = datetime.date.today()
        monthly_labels = []
        monthly_percentages = []
        monthly_attended = []
        monthly_absent = []
        for offset in range(5, -1, -1):
            total_m = (today.year * 12 + (today.month - 1)) - offset
            m_year, m_idx = divmod(total_m, 12)
            m_num = m_idx + 1
            m_prefix = f"{m_year:04d}-{m_num:02d}"
            m_sessions = {d for d in effective_sessions if d.startswith(m_prefix)}
            m_att = len(set(present_by_day.keys()) & m_sessions)
            m_tot = len(m_sessions)
            m_abs = max(0, m_tot - m_att)
            m_pct = round((m_att / m_tot * 100), 1) if m_tot > 0 else 0.0
            monthly_labels.append(datetime.date(m_year, m_num, 1).strftime("%b %y"))
            monthly_attended.append(m_att)
            monthly_absent.append(m_abs)
            monthly_percentages.append(m_pct)

        subjects_sorted = sorted(subject_counts.items(), key=lambda kv: kv[1]["present"] + kv[1]["late"], reverse=True)[:8]

        return {
            "profile": profile,
            "overall_percentage": overall_pct,
            "min_required_percentage": min_pct,
            "standing": "Good Standing" if (overall_pct >= min_pct or total_working_days == 0) else f"Low Attendance (< {min_pct:.0f}%)",
            "on_time_days": on_time_days,
            "late_days": late_days,
            "attended_days": attended_days,
            "absent_days": absent_days,
            "leave_days": leave_days,
            "total_working_days": total_working_days,
            "breakdown": {
                "labels": ["On-Time Present", "Late", "Absent", "Approved Leave"],
                "values": [on_time_days, late_days, absent_days, leave_days],
            },
            "monthly_trend": {
                "labels": monthly_labels,
                "percentages": monthly_percentages,
                "attended": monthly_attended,
                "absent": monthly_absent,
            },
            "subject_breakdown": {
                "labels": [k for k, _ in subjects_sorted],
                "on_time": [v["present"] for _, v in subjects_sorted],
                "late": [v["late"] for _, v in subjects_sorted],
            },
            "recent_records": my_rows[:5],
        }

    @staticmethod
    def get_calendar_heatmap(month_str: str = None, employee_code: str = None) -> dict:
        """Builds a monthly day-by-day status map (Present/Late/Leave/Holiday/Absent/Weekend/Future)."""
        today = datetime.date.today()
        if month_str:
            try:
                year, month = [int(x) for x in month_str.split("-")[:2]]
                if not (1 <= month <= 12):
                    raise ValueError()
            except Exception:
                year, month = today.year, today.month
        else:
            year, month = today.year, today.month

        holidays_map = leave_service.get_holiday_dates_map()
        leaves_map = leave_service.get_approved_leave_dates_map()
        num_days = calendar.monthrange(year, month)[1]
        first_weekday = datetime.date(year, month, 1).weekday()  # 0=Mon..6=Sun

        emp_id = None
        emp_name = "All Staff & Students"
        if employee_code:
            with db.get_connection() as conn:
                cur = conn.cursor()
                cur.execute("SELECT id, full_name FROM employees WHERE employee_code = ?", (str(employee_code),))
                row = cur.fetchone()
                if row:
                    emp_id = row["id"]
                    emp_name = f"{row['full_name']} ({employee_code})"

        day_records = {}
        with db.get_connection() as conn:
            cur = conn.cursor()
            if employee_code:
                cur.execute("SELECT date, status, shift_status FROM attendance WHERE student_id = ?", (str(employee_code),))
            else:
                cur.execute("SELECT date, status, shift_status FROM attendance")
            for r in cur.fetchall():
                d_obj = _parse_iso_date(r["date"])
                if not d_obj or d_obj.year != year or d_obj.month != month:
                    continue
                d_iso = d_obj.strftime("%Y-%m-%d")
                info = day_records.setdefault(d_iso, {"present": 0, "late": 0, "absent": 0})
                if r["status"] == "Present":
                    info["present"] += 1
                    if r["shift_status"] == "Late":
                        info["late"] += 1
                else:
                    info["absent"] += 1

        emp_leave_dates = leaves_map.get(emp_id, set()) if emp_id else set()
        days = []
        counts = {"present": 0, "late": 0, "absent": 0, "leave": 0, "holiday": 0}

        for day_num in range(1, num_days + 1):
            d = datetime.date(year, month, day_num)
            d_iso = d.strftime("%Y-%m-%d")
            rec = day_records.get(d_iso)
            note = ""

            if d_iso in holidays_map:
                status = "holiday"
                note = holidays_map[d_iso]
                counts["holiday"] += 1
            elif employee_code and d_iso in emp_leave_dates:
                status = "leave"
                note = "Approved Leave"
                counts["leave"] += 1
            elif rec and rec["present"] > 0:
                if employee_code and rec["late"] > 0:
                    status = "late"
                    note = "Late Check-In"
                    counts["late"] += 1
                else:
                    status = "present"
                    note = f"{rec['present']} present" + (f", {rec['late']} late" if rec["late"] else "")
                    counts["present"] += 1
            elif d > today:
                status = "future"
            elif d.weekday() >= 5:
                status = "weekend"
            else:
                if employee_code:
                    status = "absent" if (rec and rec["absent"] > 0) or (d <= today) else "none"
                    if status == "absent":
                        counts["absent"] += 1
                else:
                    status = "none"

            days.append({
                "date": d_iso,
                "day": day_num,
                "weekday": d.weekday(),
                "status": status,
                "present_count": rec["present"] if rec else 0,
                "late_count": rec["late"] if rec else 0,
                "note": note,
            })

        return {
            "month": f"{year:04d}-{month:02d}",
            "month_label": datetime.date(year, month, 1).strftime("%B %Y"),
            "first_weekday": first_weekday,
            "employee_code": employee_code,
            "employee_label": emp_name,
            "summary": counts,
            "days": days,
        }

    @staticmethod
    def send_low_attendance_alerts(threshold_pct: float = 75.0, actor: str = "Admin") -> dict:
        """Creates in-app warnings and emails all students/employees below threshold."""
        flagged = ReportService.get_low_attendance_employees(threshold_pct=threshold_pct)
        if not flagged:
            return {"success": True, "notified": 0, "emailed": 0, "message": f"No users are currently below {threshold_pct}%."}

        smtp_ready = email_service.get_effective_config()["configured"]
        notified = 0
        emailed = 0

        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT employee_id, id FROM users WHERE employee_id IS NOT NULL")
            emp_to_user = {r["employee_id"]: r["id"] for r in cur.fetchall()}

        for item in flagged:
            uid = emp_to_user.get(item["employee_id"])
            msg = (
                f"Your attendance is currently {item['percentage']}% "
                f"({item['attended_sessions']}/{item['total_sessions']} sessions), "
                f"below the required {threshold_pct:.0f}%."
            )
            audit_service.create_notification(
                title="Low Attendance Warning",
                message=msg,
                user_id=uid,
                notif_type="warning",
            )
            notified += 1

            email_addr = item.get("email") or ""
            if smtp_ready and "@" in email_addr and not email_addr.endswith(".local"):
                ok, _ = email_service.send_email(
                    email_addr,
                    subject=f"Attendance Alert: {item['percentage']}% (Below {threshold_pct:.0f}%)",
                    plain_body=f"Hello {item['full_name']},\n\n{msg}\n\nPlease contact your faculty/HR if you have approved leave.\n\n- Attendance Studio 2.0",
                )
                if ok:
                    emailed += 1

        audit_service.log_action(
            "LOW_ATTENDANCE_ALERTS_SENT",
            username=actor,
            details=f"Notified {notified} user(s), emailed {emailed} (threshold {threshold_pct}%)",
        )
        email_note = f", emailed {emailed}" if smtp_ready else " (configure SMTP to also send emails)"
        return {
            "success": True,
            "notified": notified,
            "emailed": emailed,
            "smtp_configured": smtp_ready,
            "message": f"Sent {notified} in-app warning(s){email_note}.",
        }

    @staticmethod
    def send_report_email(recipients: list, report_type: str = "daily", export_format: str = "excel", actor: str = "Admin") -> dict:
        """Generates an Excel/CSV/PDF report and emails it as an attachment."""
        if not email_service.get_effective_config()["configured"]:
            return {"success": False, "message": "SMTP is not configured yet. Configure it in Shift Rules & Setup first."}

        clean_recipients = [str(r).strip() for r in (recipients or []) if str(r).strip() and "@" in str(r)]
        if not clean_recipients:
            return {"success": False, "message": "Please provide at least one valid recipient email address."}

        file_bytes, mime_type, filename = ReportService.generate_export(report_type=report_type, export_format=export_format)
        today_str = datetime.date.today().strftime("%d-%m-%Y")
        ok, err = email_service.send_email(
            clean_recipients,
            subject=f"Attendance Studio - {report_type.replace('_', ' ').title()} Report ({today_str})",
            plain_body=f"Attached is the {report_type.replace('_', ' ')} attendance report generated on {today_str} by {actor}.",
            attachments=[{"filename": filename, "bytes": file_bytes, "mime_type": mime_type}],
        )
        if not ok:
            return {"success": False, "message": f"Failed to send report email: {err}"}

        audit_service.log_action(
            "REPORT_EMAILED",
            username=actor,
            details=f"Emailed {filename} to {', '.join(clean_recipients)}",
        )
        return {"success": True, "message": f"Report '{filename}' emailed to {len(clean_recipients)} recipient(s)."}

    @staticmethod
    def generate_export(report_type: str = "daily", export_format: str = "excel", 
                        date_from: str = None, date_to: str = None, department_id: int = None) -> tuple[bytes, str, str]:
        """Generates downloadable Excel (.xlsx), CSV, or Printable HTML file buffer.
        Returns: (file_bytes, mime_type, filename)
        """
        now = datetime.datetime.now()
        timestamp = now.strftime("%Y%m%d_%H%M%S")

        if report_type == "low_attendance":
            data = ReportService.get_low_attendance_employees()
            df = pd.DataFrame(data)
            if df.empty:
                df = pd.DataFrame(columns=["employee_code", "full_name", "department", "attended_sessions", "total_sessions", "percentage"])
            df.rename(columns={
                "employee_code": "Employee/Student ID",
                "full_name": "Full Name",
                "department": "Department",
                "designation": "Role / Designation",
                "attended_sessions": "Sessions Attended",
                "total_sessions": "Total Sessions",
                "percentage": "Attendance %"
            }, inplace=True)
            filename_base = f"low_attendance_report_{timestamp}"

        else:
            # Query standard attendance records
            records_res = attendance_service.get_attendance_history(
                date_from=date_from,
                date_to=date_to,
                department_id=department_id,
                limit=10000
            )
            records = records_res["records"]
            if not records:
                df = pd.DataFrame(columns=["Date", "Student ID", "Name", "Department", "Check-In", "Check-Out", "Duration (Mins)", "Status", "Shift Status", "Subject"])
            else:
                formatted_records = []
                for r in records:
                    formatted_records.append({
                        "Date": r.get("date"),
                        "Student ID": r.get("student_id"),
                        "Name": r.get("name"),
                        "Department": r.get("department_name") or "General",
                        "Check-In": r.get("check_in_time") or r.get("time"),
                        "Check-Out": r.get("check_out_time") or "N/A",
                        "Duration (Mins)": r.get("duration_minutes", 0),
                        "Status": r.get("status"),
                        "Shift Status": r.get("shift_status", "On-Time"),
                        "Subject": r.get("subject", "General")
                    })
                df = pd.DataFrame(formatted_records)
            filename_base = f"attendance_{report_type}_{timestamp}"

        # Export according to chosen format
        if export_format == "pdf":
            headers = list(df.columns)
            rows = [[str(v) for v in row] for row in df.fillna("").values.tolist()]
            if report_type == "low_attendance":
                pdf_title = "Low Attendance Compliance Report"
                summary = [
                    ("Flagged Individuals", str(len(rows))),
                    ("Policy Threshold", "< 75%"),
                    ("Report Type", "Compliance"),
                ]
            else:
                present_n = sum(1 for r in rows if "Present" in r)
                late_n = sum(1 for r in rows if "Late" in r)
                pdf_title = "Attendance Activity Report"
                summary = [
                    ("Total Records", str(len(rows))),
                    ("Present Entries", str(present_n)),
                    ("Late Entries", str(late_n)),
                ]
            pdf_bytes = build_attendance_pdf(
                title=pdf_title,
                subtitle=f"Attendance Studio 2.0  |  Type: {report_type.upper()}",
                summary_items=summary,
                headers=headers,
                rows=rows,
            )
            return pdf_bytes, "application/pdf", f"{filename_base}.pdf"

        elif export_format == "csv":
            csv_str = df.to_csv(index=False)
            return csv_str.encode("utf-8"), "text/csv", f"{filename_base}.csv"

        elif export_format == "html":
            html_table = df.to_html(classes="report-table", index=False)
            html_content = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>Attendance Report - {timestamp}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; margin: 40px; color: #1e293b; }}
  h1 {{ color: #0f172a; margin-bottom: 5px; }}
  .meta {{ color: #64748b; font-size: 14px; margin-bottom: 24px; }}
  .report-table {{ width: 100%; border-collapse: collapse; margin-top: 15px; }}
  .report-table th, .report-table td {{ border: 1px solid #cbd5e1; padding: 10px 14px; text-align: left; font-size: 14px; }}
  .report-table th {{ background-color: #f1f5f9; font-weight: 600; }}
  .report-table tr:nth-child(even) {{ background-color: #f8fafc; }}
  @media print {{
    body {{ margin: 10px; }}
    .no-print {{ display: none; }}
  }}
</style>
</head>
<body>
  <div class="no-print" style="margin-bottom: 20px;">
    <button onclick="window.print()" style="padding: 8px 16px; background: #3b82f6; color: white; border: none; border-radius: 6px; cursor: pointer; font-weight: 600;">Print Report / Save as PDF</button>
  </div>
  <h1>Enterprise Attendance Report</h1>
  <div class="meta">Generated on: {now.strftime('%Y-%m-%d %I:%M:%S %p')} | Type: {report_type.upper()}</div>
  {html_table}
</body>
</html>"""
            return html_content.encode("utf-8"), "text/html", f"{filename_base}.html"

        else: # Default Excel
            output = io.BytesIO()
            with pd.ExcelWriter(output, engine='openpyxl') as writer:
                df.to_excel(writer, sheet_name="Attendance Data", index=False)
            excel_bytes = output.getvalue()
            return excel_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", f"{filename_base}.xlsx"

report_service = ReportService()

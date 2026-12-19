import datetime
from backend.models.database import db
from backend.services.audit_service import audit_service
from backend.services.email_service import email_service
from backend.services.leave_service import leave_service, _parse_iso_date
from backend.services.sms_service import sms_service


def _normalize_dates(date_str: str = None) -> tuple[str, str]:
    """Returns (date_iso 'YYYY-MM-DD', date_dmy 'DD-MM-YYYY')."""
    d = _parse_iso_date(date_str) if date_str else datetime.date.today()
    if not d:
        d = datetime.date.today()
    return d.strftime("%Y-%m-%d"), d.strftime("%d-%m-%Y")


class ParentAlertService:
    """Sends SMS, Email, and In-App absent notifications to parents/guardians."""

    @staticmethod
    def build_absent_message(student_name: str, student_code: str, date_dmy: str, parent_name: str = None, subject: str = None) -> str:
        greeting = f"Dear {parent_name.strip()}" if parent_name and parent_name.strip() else "Dear Parent/Guardian"
        subj_part = f" for {subject}" if subject and subject.strip() and subject.strip().lower() not in ("general", "general shift") else ""
        return (
            f"{greeting}, your ward {student_name} (ID: {student_code}) was marked ABSENT"
            f" on {date_dmy}{subj_part}. Please contact the institution if this is unexpected."
        )

    @staticmethod
    def _already_sent_map(date_iso: str) -> dict:
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT student_code, status, channel, created_at
                FROM parent_alert_logs
                WHERE alert_date = ? AND status IN ('sent', 'demo')
                ORDER BY id DESC
                """,
                (date_iso,),
            )
            out = {}
            for r in cur.fetchall():
                out.setdefault(str(r["student_code"]), dict(r))
            return out

    @staticmethod
    def send_absent_alert_for_employee(
        employee_row: dict,
        alert_date: str = None,
        subject: str = None,
        actor: str = "System",
        force: bool = False,
    ) -> dict:
        date_iso, date_dmy = _normalize_dates(alert_date)
        emp_id = employee_row.get("id") or employee_row.get("employee_id")
        code = str(employee_row.get("employee_code") or employee_row.get("student_id") or "")
        name = employee_row.get("full_name") or employee_row.get("name") or code
        parent_name = (employee_row.get("parent_name") or "").strip() or None
        parent_phone = (employee_row.get("parent_phone") or "").strip() or None
        parent_email = (employee_row.get("parent_email") or "").strip() or None

        if not emp_id or not code:
            return {"success": False, "status": "invalid", "message": "Invalid student profile."}

        if not force:
            sent_map = ParentAlertService._already_sent_map(date_iso)
            if code in sent_map:
                return {
                    "success": True,
                    "status": "already_sent",
                    "student_code": code,
                    "student_name": name,
                    "message": f"Parent alert already sent for {name} on {date_dmy}.",
                }

        msg_text = ParentAlertService.build_absent_message(name, code, date_dmy, parent_name=parent_name, subject=subject)
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        sms_configured = sms_service.get_effective_config()["configured"]
        smtp_configured = email_service.get_effective_config()["configured"]

        channels_used = []
        details_parts = []
        sms_live = False
        email_live = False
        overall_status = "no_contact"

        if parent_phone:
            if sms_configured:
                ok, info = sms_service.send_sms(parent_phone, msg_text)
                if ok:
                    sms_live = True
                    channels_used.append("sms")
                    details_parts.append(f"SMS sent to {parent_phone}")
                else:
                    details_parts.append(f"SMS failed ({info})")
            else:
                channels_used.append("demo_sms")
                details_parts.append(f"Demo SMS queued for {parent_phone} (Twilio not configured)")
                print(f"[PARENT ABSENT SMS DEMO] To: {parent_phone} | {msg_text}")

        if parent_email and "@" in parent_email:
            if smtp_configured:
                ok, info = email_service.send_email(
                    parent_email,
                    subject=f"Absent Alert: {name} ({code}) - {date_dmy}",
                    plain_body=msg_text,
                )
                if ok:
                    email_live = True
                    channels_used.append("email")
                    details_parts.append(f"Email sent to {parent_email}")
                else:
                    details_parts.append(f"Email failed ({info})")
            else:
                channels_used.append("demo_email")
                details_parts.append(f"Demo Email queued for {parent_email} (SMTP not configured)")
                print(f"[PARENT ABSENT EMAIL DEMO] To: {parent_email} | {msg_text}")

        if sms_live or email_live:
            overall_status = "sent"
        elif any(c.startswith("demo_") for c in channels_used):
            overall_status = "demo"
        elif parent_phone or parent_email:
            overall_status = "failed"
        else:
            overall_status = "no_contact"
            channels_used.append("in_app")
            details_parts.append("No parent phone/email registered; sent in-app notification only")

        # Always deliver in-app notification to student account (and teacher/admin bell)
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT id FROM users WHERE employee_id = ?", (emp_id,))
            stu_user = cur.fetchone()
            cur.execute(
                """
                INSERT INTO parent_alert_logs (
                    employee_id, student_code, student_name, alert_date,
                    parent_name, parent_phone, parent_email, channel,
                    status, message, details, triggered_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    emp_id,
                    code,
                    name,
                    date_iso,
                    parent_name,
                    parent_phone,
                    parent_email,
                    ",".join(channels_used),
                    overall_status,
                    msg_text,
                    "; ".join(details_parts),
                    actor,
                    now_str,
                ),
            )
            log_id = cur.lastrowid
            conn.commit()

        if stu_user:
            audit_service.create_notification(
                title=f"Absent Notice Sent ({date_dmy})",
                message=msg_text,
                user_id=stu_user["id"],
                notif_type="danger",
            )

        audit_service.create_notification(
            title=f"Parent Absent Alert: {name}",
            message=f"{date_dmy} — {'; '.join(details_parts)}",
            user_id=None,
            notif_type="warning" if overall_status in ("demo", "no_contact") else ("success" if overall_status == "sent" else "danger"),
        )

        audit_service.log_action(
            "PARENT_ABSENT_ALERT",
            username=actor,
            entity_type="parent_alert",
            entity_id=str(log_id),
            details=f"{name} ({code}) on {date_dmy} [{overall_status}: {','.join(channels_used)}]",
        )

        return {
            "success": True,
            "log_id": log_id,
            "student_code": code,
            "student_name": name,
            "parent_name": parent_name,
            "parent_phone": parent_phone,
            "parent_email": parent_email,
            "channel": ",".join(channels_used),
            "status": overall_status,
            "sms_live": sms_live,
            "email_live": email_live,
            "message": msg_text,
            "details": "; ".join(details_parts),
        }

    @staticmethod
    def get_absent_students_preview(target_date: str = None) -> dict:
        """Lists active students/employees who are absent (excluding holidays & approved leaves) on target_date."""
        date_iso, date_dmy = _normalize_dates(target_date)
        holidays_map = leave_service.get_holiday_dates_map()
        if date_iso in holidays_map:
            return {
                "date": date_iso,
                "date_display": date_dmy,
                "is_holiday": True,
                "holiday_name": holidays_map[date_iso],
                "absent_students": [],
                "total_absent": 0,
            }

        leaves_map = leave_service.get_approved_leave_dates_map()
        sent_map = ParentAlertService._already_sent_map(date_iso)

        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT DISTINCT student_id FROM attendance
                WHERE (date = ? OR date = ?) AND status = 'Present'
                """,
                (date_dmy, date_iso),
            )
            present_codes = {str(r["student_id"]) for r in cur.fetchall()}

            cur.execute(
                """
                SELECT e.id, e.employee_code, e.full_name, e.email, e.phone,
                       e.parent_name, e.parent_phone, e.parent_email,
                       d.name as department_name
                FROM employees e
                LEFT JOIN departments d ON e.department_id = d.id
                WHERE e.status = 'active'
                ORDER BY e.full_name ASC
                """
            )
            all_emps = [dict(r) for r in cur.fetchall()]

        absent = []
        for e in all_emps:
            code = str(e["employee_code"])
            if code in present_codes:
                continue
            if date_iso in leaves_map.get(e["id"], set()):
                continue
            prev = sent_map.get(code)
            e["already_notified"] = bool(prev)
            e["last_alert_status"] = prev["status"] if prev else None
            e["last_alert_channel"] = prev["channel"] if prev else None
            absent.append(e)

        return {
            "date": date_iso,
            "date_display": date_dmy,
            "is_holiday": False,
            "holiday_name": None,
            "absent_students": absent,
            "total_absent": len(absent),
        }

    @staticmethod
    def notify_absent_students_for_date(target_date: str = None, actor: str = "Admin", force: bool = False) -> dict:
        preview = ParentAlertService.get_absent_students_preview(target_date)
        if preview["is_holiday"]:
            return {
                "success": True,
                "date": preview["date"],
                "total_absent": 0,
                "sent_count": 0,
                "skipped_count": 0,
                "no_contact_count": 0,
                "results": [],
                "message": f"{preview['date_display']} is a holiday ({preview['holiday_name']}). No parent alerts sent.",
            }

        absent = preview["absent_students"]
        if not absent:
            return {
                "success": True,
                "date": preview["date"],
                "total_absent": 0,
                "sent_count": 0,
                "skipped_count": 0,
                "no_contact_count": 0,
                "results": [],
                "message": f"No absent students found on {preview['date_display']}!",
            }

        results = []
        sent_cnt = 0
        skipped_cnt = 0
        no_contact_cnt = 0
        demo_cnt = 0

        for emp in absent:
            r = ParentAlertService.send_absent_alert_for_employee(
                emp,
                alert_date=preview["date"],
                actor=actor,
                force=force,
            )
            results.append(r)
            st = r.get("status")
            if st == "already_sent":
                skipped_cnt += 1
            elif st == "sent":
                sent_cnt += 1
            elif st == "demo":
                demo_cnt += 1
            elif st == "no_contact":
                no_contact_cnt += 1

        summary_parts = []
        if sent_cnt:
            summary_parts.append(f"{sent_cnt} sent live")
        if demo_cnt:
            summary_parts.append(f"{demo_cnt} queued in demo mode")
        if no_contact_cnt:
            summary_parts.append(f"{no_contact_cnt} missing parent phone/email")
        if skipped_cnt:
            summary_parts.append(f"{skipped_cnt} already notified")

        return {
            "success": True,
            "date": preview["date"],
            "date_display": preview["date_display"],
            "total_absent": len(absent),
            "sent_count": sent_cnt,
            "demo_count": demo_cnt,
            "skipped_count": skipped_cnt,
            "no_contact_count": no_contact_cnt,
            "results": results,
            "message": f"Processed {len(absent)} absent student(s) for {preview['date_display']}: " + (", ".join(summary_parts) or "done") + ".",
        }

    @staticmethod
    def list_alert_logs(limit: int = 100, alert_date: str = None) -> list:
        with db.get_connection() as conn:
            cur = conn.cursor()
            if alert_date:
                date_iso, _ = _normalize_dates(alert_date)
                cur.execute(
                    "SELECT * FROM parent_alert_logs WHERE alert_date = ? ORDER BY id DESC LIMIT ?",
                    (date_iso, limit),
                )
            else:
                cur.execute("SELECT * FROM parent_alert_logs ORDER BY id DESC LIMIT ?", (limit,))
            return [dict(r) for r in cur.fetchall()]


parent_alert_service = ParentAlertService()

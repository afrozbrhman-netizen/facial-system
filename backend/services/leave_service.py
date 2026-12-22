import datetime
from backend.models.database import db
from backend.services.audit_service import audit_service

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _parse_iso_date(date_str: str) -> datetime.date | None:
    """Parses YYYY-MM-DD or DD-MM-YYYY date strings safely."""
    if not date_str:
        return None
    s = str(date_str).strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _parse_time_hhmm(time_str: str) -> datetime.time | None:
    if not time_str:
        return None
    s = str(time_str).strip()
    for fmt in ("%H:%M", "%I:%M %p", "%H:%M:%S", "%I:%M:%S %p"):
        try:
            return datetime.datetime.strptime(s, fmt).time()
        except ValueError:
            continue
    return None


class LeaveHolidayTimetableService:
    """Manages Leave Applications, Holiday Calendar, and Weekly Timetable / Auto-Select."""

    # ------------------------------------------------------------------
    # LEAVES
    # ------------------------------------------------------------------
    @staticmethod
    def ensure_employee_profile_for_user(user_id: int) -> int | None:
        """Ensures a user (e.g. Teacher/HR created in Settings) has a linked employees row for leaves."""
        if not user_id:
            return None
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT id, username, email, phone, role, staff_role, full_name, employee_id
                FROM users WHERE id = ?
                """,
                (user_id,),
            )
            u = cur.fetchone()
            if not u:
                return None
            if u["employee_id"]:
                return int(u["employee_id"])

            cur.execute("SELECT id FROM employees WHERE LOWER(employee_code) = LOWER(?) LIMIT 1", (u["username"],))
            existing_emp = cur.fetchone()
            if existing_emp:
                emp_id = int(existing_emp["id"])
            else:
                now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                desig = u["staff_role"] or ("Administrator" if u["role"] == "admin" else "Faculty / HR")
                cur.execute(
                    """
                    INSERT INTO employees (
                        employee_code, full_name, email, phone, department_id,
                        designation_class, joining_date, status, created_at
                    ) VALUES (?, ?, ?, ?, (SELECT id FROM departments ORDER BY id ASC LIMIT 1), ?, ?, 'active', ?)
                    """,
                    (u["username"], u["full_name"] or u["username"], u["email"], u["phone"], desig, now, now),
                )
                emp_id = int(cur.lastrowid)

            cur.execute("UPDATE users SET employee_id = ? WHERE id = ?", (emp_id, user_id))
            conn.commit()
            return emp_id

    @staticmethod
    def list_applicants() -> list:
        """Lists all active Students and Teachers/HR with full profile details for Admin leave approval."""
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT e.id as employee_id, e.employee_code, e.full_name, e.email, e.phone,
                       e.designation_class, e.profile_photo_path,
                       e.parent_name, e.parent_phone, e.parent_email,
                       d.name as department_name,
                       u.id as user_id, u.username, u.role as user_role, u.staff_role,
                       (SELECT COUNT(*) FROM attendance a
                        WHERE a.student_id = e.employee_code AND a.status IN ('Present', 'Late')) as present_days
                FROM employees e
                LEFT JOIN departments d ON e.department_id = d.id
                LEFT JOIN users u ON u.employee_id = e.id
                WHERE e.status = 'active'
                ORDER BY e.full_name ASC
                """
            )
            items = []
            seen_user_ids = set()
            for r in cur.fetchall():
                item = dict(r)
                if item.get("user_id"):
                    seen_user_ids.add(item["user_id"])
                u_role = (item.get("user_role") or "").lower()
                if u_role == "admin":
                    continue
                is_teacher = u_role in ("teacher_hr", "faculty", "teacher", "hr")
                item["applicant_type"] = "Teacher / HR" if is_teacher else "Student"
                item["role_title"] = item.get("staff_role") or (
                    "Faculty / HR" if is_teacher else (item.get("designation_class") or "Student")
                )
                items.append(item)

            # Also include Teacher/HR users created via Settings who don't have an employees row yet
            cur.execute(
                """
                SELECT u.id as user_id, u.username, u.email, u.phone, u.role as user_role,
                       u.staff_role, COALESCE(u.full_name, u.username) as full_name
                FROM users u
                WHERE u.status = 'active' AND u.role = 'teacher_hr'
                ORDER BY COALESCE(u.full_name, u.username) ASC
                """
            )
            for u in cur.fetchall():
                if u["user_id"] in seen_user_ids:
                    continue
                items.append({
                    "employee_id": None,
                    "user_id": u["user_id"],
                    "employee_code": u["username"],
                    "username": u["username"],
                    "full_name": u["full_name"],
                    "email": u["email"],
                    "phone": u["phone"],
                    "designation_class": u["staff_role"] or "Faculty / HR",
                    "profile_photo_path": None,
                    "parent_name": None,
                    "parent_phone": None,
                    "parent_email": None,
                    "department_name": "Faculty / HR",
                    "user_role": u["user_role"],
                    "staff_role": u["staff_role"],
                    "applicant_type": "Teacher / HR",
                    "role_title": u["staff_role"] or "Faculty / HR",
                    "present_days": 0,
                })
            return items

    @staticmethod
    def apply_leave(employee_id: int, start_date: str, end_date: str, leave_type: str = "Casual",
                    reason: str = "", actor: str = "", auto_approve: bool = False, approved_by: str = None) -> dict:
        d_start = _parse_iso_date(start_date)
        d_end = _parse_iso_date(end_date)
        if not d_start or not d_end:
            return {"success": False, "message": "Please provide valid start and end dates."}
        if d_end < d_start:
            return {"success": False, "message": "End date cannot be before start date."}

        leave_type = (leave_type or "Casual").strip()
        start_iso = d_start.strftime("%Y-%m-%d")
        end_iso = d_end.strftime("%Y-%m-%d")
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        initial_status = "Approved" if auto_approve else "Pending"
        approver_name = (approved_by or actor or "Admin") if auto_approve else None

        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT e.id, e.full_name, e.employee_code, u.id as target_user_id
                FROM employees e
                LEFT JOIN users u ON u.employee_id = e.id
                WHERE e.id = ?
                """,
                (employee_id,),
            )
            emp = cur.fetchone()
            if not emp:
                return {"success": False, "message": "Employee/student profile not found for this account."}

            cur.execute(
                """
                INSERT INTO leaves (employee_id, start_date, end_date, leave_type, reason, status, approved_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (employee_id, start_iso, end_iso, leave_type, (reason or "").strip(), initial_status, approver_name, now_str),
            )
            leave_id = cur.lastrowid
            if auto_approve:
                approvers = []
            else:
                # Notify Admin approvers when a student/teacher requests leave
                cur.execute("SELECT id FROM users WHERE role = 'admin' AND status = 'active'")
                approvers = [r["id"] for r in cur.fetchall()]
            conn.commit()

        if auto_approve:
            if emp["target_user_id"]:
                audit_service.create_notification(
                    title="Leave Approved",
                    message=f"Your {leave_type} leave ({start_iso} to {end_iso}) was approved by {approver_name}.",
                    user_id=emp["target_user_id"],
                    notif_type="success",
                )
            audit_service.log_action(
                "LEAVE_APPROVED",
                username=approver_name,
                entity_type="leave",
                entity_id=str(leave_id),
                details=f"Direct approval for {emp['full_name']} ({emp['employee_code']}): {start_iso} to {end_iso}",
            )
            return {
                "success": True,
                "message": f"Leave approved for {emp['full_name']} ({start_iso} to {end_iso}).",
                "leave_id": leave_id,
                "status": "Approved",
            }

        for uid in approvers:
            audit_service.create_notification(
                title=f"New Leave Request: {emp['full_name']}",
                message=f"{emp['full_name']} ({emp['employee_code']}) requested {leave_type} leave from {start_iso} to {end_iso}.",
                user_id=uid,
                notif_type="info",
            )

        audit_service.log_action(
            "LEAVE_APPLIED",
            username=actor or emp["employee_code"],
            entity_type="leave",
            entity_id=str(leave_id),
            details=f"{emp['full_name']} ({leave_type}): {start_iso} to {end_iso}",
        )
        return {
            "success": True,
            "message": f"Leave request submitted ({start_iso} to {end_iso}). Waiting for admin approval.",
            "leave_id": leave_id,
            "status": "Pending",
        }

    @staticmethod
    def list_leaves(employee_id: int = None, status: str = None, role_filter: str = None, search: str = None) -> list:
        with db.get_connection() as conn:
            cur = conn.cursor()
            query = """
                SELECT l.*, e.employee_code, e.full_name, e.email, e.phone,
                       e.designation_class, e.profile_photo_path,
                       e.parent_name, e.parent_phone, e.parent_email,
                       d.name as department_name,
                       (SELECT u.role FROM users u WHERE u.employee_id = e.id ORDER BY u.id ASC LIMIT 1) as user_role,
                       (SELECT u.staff_role FROM users u WHERE u.employee_id = e.id ORDER BY u.id ASC LIMIT 1) as staff_role,
                       (SELECT COUNT(*) FROM attendance a
                        WHERE a.student_id = e.employee_code AND a.status IN ('Present', 'Late')) as present_days
                FROM leaves l
                JOIN employees e ON l.employee_id = e.id
                LEFT JOIN departments d ON e.department_id = d.id
                WHERE 1=1
            """
            params = []
            if employee_id is not None:
                query += " AND l.employee_id = ?"
                params.append(employee_id)
            if status:
                query += " AND l.status = ?"
                params.append(status)
            query += " ORDER BY l.id DESC"
            cur.execute(query, params)

            term = (search or "").strip().lower()
            rf = (role_filter or "").strip().lower()
            results = []
            for r in cur.fetchall():
                item = dict(r)
                u_role = (item.get("user_role") or "").lower()
                is_teacher = u_role in ("teacher_hr", "faculty", "teacher", "hr")
                item["applicant_type"] = "Teacher / HR" if is_teacher else "Student"
                item["role_title"] = item.get("staff_role") or (
                    "Faculty / HR" if is_teacher else (item.get("designation_class") or "Student")
                )
                d_s = _parse_iso_date(item.get("start_date"))
                d_e = _parse_iso_date(item.get("end_date"))
                item["total_days"] = ((d_e - d_s).days + 1) if (d_s and d_e and d_e >= d_s) else 1

                if rf == "teacher_hr" and not is_teacher:
                    continue
                if rf == "student_employee" and is_teacher:
                    continue
                if term:
                    hay = " ".join(
                        str(item.get(k) or "")
                        for k in ("full_name", "employee_code", "department_name", "email", "phone", "role_title", "designation_class")
                    ).lower()
                    if term not in hay:
                        continue
                results.append(item)
            return results

    @staticmethod
    def review_leave(leave_id: int, decision: str, reviewer: str = "Admin") -> dict:
        if decision not in ("Approved", "Rejected"):
            return {"success": False, "message": "Decision must be 'Approved' or 'Rejected'."}

        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT l.*, e.full_name, e.employee_code, u.id as user_id
                FROM leaves l
                JOIN employees e ON l.employee_id = e.id
                LEFT JOIN users u ON u.employee_id = e.id
                WHERE l.id = ?
                """,
                (leave_id,),
            )
            leave = cur.fetchone()
            if not leave:
                return {"success": False, "message": "Leave request not found."}

            cur.execute(
                "UPDATE leaves SET status = ?, approved_by = ? WHERE id = ?",
                (decision, reviewer, leave_id),
            )
            conn.commit()

        if leave["user_id"]:
            audit_service.create_notification(
                title=f"Leave {decision}",
                message=f"Your {leave['leave_type']} leave ({leave['start_date']} to {leave['end_date']}) was {decision.lower()} by {reviewer}.",
                user_id=leave["user_id"],
                notif_type="success" if decision == "Approved" else "warning",
            )

        audit_service.log_action(
            f"LEAVE_{decision.upper()}",
            username=reviewer,
            entity_type="leave",
            entity_id=str(leave_id),
            details=f"{decision} {leave['full_name']} ({leave['start_date']} to {leave['end_date']})",
        )
        return {"success": True, "message": f"Leave request for {leave['full_name']} marked as {decision}."}

    @staticmethod
    def delete_leave(leave_id: int, user_id: int = None, is_admin_or_teacher: bool = False, actor: str = "") -> dict:
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT l.*, u.id as owner_user_id
                FROM leaves l
                LEFT JOIN users u ON u.employee_id = l.employee_id
                WHERE l.id = ?
                """,
                (leave_id,),
            )
            leave = cur.fetchone()
            if not leave:
                return {"success": False, "message": "Leave request not found."}

            if not is_admin_or_teacher:
                if leave["owner_user_id"] != user_id or leave["status"] != "Pending":
                    return {"success": False, "message": "You can only cancel your own pending leave requests."}

            cur.execute("DELETE FROM leaves WHERE id = ?", (leave_id,))
            conn.commit()

        audit_service.log_action("LEAVE_DELETED", username=actor, entity_type="leave", entity_id=str(leave_id))
        return {"success": True, "message": "Leave request removed."}

    @staticmethod
    def get_approved_leave_dates_map() -> dict:
        """Returns {employee_id: set(date_iso_str, ...)} for all approved leaves."""
        result = {}
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT employee_id, start_date, end_date FROM leaves WHERE status = 'Approved'")
            for r in cur.fetchall():
                d_start = _parse_iso_date(r["start_date"])
                d_end = _parse_iso_date(r["end_date"])
                if not d_start or not d_end:
                    continue
                bucket = result.setdefault(r["employee_id"], set())
                curr = d_start
                while curr <= d_end:
                    bucket.add(curr.strftime("%Y-%m-%d"))
                    curr += datetime.timedelta(days=1)
        return result

    # ------------------------------------------------------------------
    # HOLIDAYS
    # ------------------------------------------------------------------
    @staticmethod
    def list_holidays() -> list:
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM holidays ORDER BY holiday_date ASC")
            return [dict(r) for r in cur.fetchall()]

    @staticmethod
    def add_holiday(holiday_date: str, name: str, description: str = "", actor: str = "Admin") -> dict:
        d = _parse_iso_date(holiday_date)
        if not d:
            return {"success": False, "message": "Please provide a valid holiday date."}
        name = (name or "").strip()
        if not name:
            return {"success": False, "message": "Holiday name is required."}
        date_iso = d.strftime("%Y-%m-%d")
        try:
            with db.get_connection() as conn:
                cur = conn.cursor()
                cur.execute(
                    "INSERT INTO holidays (holiday_date, name, description) VALUES (?, ?, ?)",
                    (date_iso, name, (description or "").strip()),
                )
                hid = cur.lastrowid
                conn.commit()
            audit_service.log_action("HOLIDAY_ADDED", username=actor, entity_type="holiday", entity_id=str(hid), details=f"{name} ({date_iso})")
            audit_service.create_notification(
                title=f"Holiday Scheduled: {name}",
                message=f"{date_iso} has been marked as a holiday. {description}".strip(),
                user_id=None,
                notif_type="info",
            )
            return {"success": True, "message": f"Holiday '{name}' added for {date_iso}.", "holiday_id": hid}
        except Exception:
            return {"success": False, "message": f"A holiday is already configured for {date_iso}."}

    @staticmethod
    def delete_holiday(holiday_id: int, actor: str = "Admin") -> dict:
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT name, holiday_date FROM holidays WHERE id = ?", (holiday_id,))
            row = cur.fetchone()
            if not row:
                return {"success": False, "message": "Holiday not found."}
            cur.execute("DELETE FROM holidays WHERE id = ?", (holiday_id,))
            conn.commit()
        audit_service.log_action("HOLIDAY_DELETED", username=actor, entity_type="holiday", entity_id=str(holiday_id), details=f"{row['name']} ({row['holiday_date']})")
        return {"success": True, "message": f"Holiday '{row['name']}' deleted."}

    @staticmethod
    def get_holiday_dates_map() -> dict:
        """Returns {date_iso_str: holiday_name}."""
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT holiday_date, name FROM holidays")
            out = {}
            for r in cur.fetchall():
                d = _parse_iso_date(r["holiday_date"])
                if d:
                    out[d.strftime("%Y-%m-%d")] = r["name"]
            return out

    # ------------------------------------------------------------------
    # TIMETABLE / SUBJECT AUTO-SELECT
    # ------------------------------------------------------------------
    @staticmethod
    def list_timetable() -> list:
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT t.*, d.name as department_name
                FROM timetable t
                LEFT JOIN departments d ON t.department_id = d.id
                ORDER BY t.day_of_week ASC, t.start_time ASC
                """
            )
            rows = []
            for r in cur.fetchall():
                item = dict(r)
                item["day_name"] = DAY_NAMES[item["day_of_week"]] if 0 <= item["day_of_week"] <= 6 else ""
                rows.append(item)
            return rows

    @staticmethod
    def get_current_class(now_dt: datetime.datetime = None) -> dict | None:
        """Returns the scheduled timetable entry matching the current weekday and time."""
        now = now_dt or datetime.datetime.now()
        weekday = now.weekday()  # 0=Mon..6=Sun
        now_t = now.time()

        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT t.*, d.name as department_name
                FROM timetable t
                LEFT JOIN departments d ON t.department_id = d.id
                WHERE t.day_of_week = ?
                ORDER BY t.start_time ASC
                """,
                (weekday,),
            )
            for r in cur.fetchall():
                t_start = _parse_time_hhmm(r["start_time"])
                t_end = _parse_time_hhmm(r["end_time"])
                if t_start and t_end and t_start <= now_t <= t_end:
                    item = dict(r)
                    item["day_name"] = DAY_NAMES[weekday]
                    return item
        return None

    @staticmethod
    def add_timetable_slot(data: dict, actor: str = "Admin") -> dict:
        try:
            day_of_week = int(data.get("day_of_week"))
        except (TypeError, ValueError):
            return {"success": False, "message": "Invalid day of week."}
        if not (0 <= day_of_week <= 6):
            return {"success": False, "message": "Day of week must be between 0 (Monday) and 6 (Sunday)."}

        start_time = str(data.get("start_time", "")).strip()
        end_time = str(data.get("end_time", "")).strip()
        subject = str(data.get("subject", "")).strip()
        category = str(data.get("category", "Classroom Lecture")).strip() or "Classroom Lecture"
        dept_id = data.get("department_id") or None
        room = str(data.get("room", "")).strip()

        t_start = _parse_time_hhmm(start_time)
        t_end = _parse_time_hhmm(end_time)
        if not t_start or not t_end:
            return {"success": False, "message": "Please provide valid start and end times (HH:MM)."}
        if t_end <= t_start:
            return {"success": False, "message": "End time must be after start time."}
        if not subject:
            return {"success": False, "message": "Subject / activity name is required."}

        # Store normalized 24-hour HH:MM for consistent sorting
        start_norm = t_start.strftime("%H:%M")
        end_norm = t_end.strftime("%H:%M")
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO timetable (day_of_week, start_time, end_time, subject, category, department_id, room, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (day_of_week, start_norm, end_norm, subject, category, int(dept_id) if dept_id else None, room, now_str),
            )
            slot_id = cur.lastrowid
            conn.commit()

        audit_service.log_action(
            "TIMETABLE_ADDED",
            username=actor,
            entity_type="timetable",
            entity_id=str(slot_id),
            details=f"{DAY_NAMES[day_of_week]} {start_norm}-{end_norm}: {subject}",
        )
        return {"success": True, "message": f"Added '{subject}' ({DAY_NAMES[day_of_week]} {start_norm}–{end_norm}).", "slot_id": slot_id}

    @staticmethod
    def delete_timetable_slot(slot_id: int, actor: str = "Admin") -> dict:
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM timetable WHERE id = ?", (slot_id,))
            deleted = cur.rowcount
            conn.commit()
        if not deleted:
            return {"success": False, "message": "Timetable entry not found."}
        audit_service.log_action("TIMETABLE_DELETED", username=actor, entity_type="timetable", entity_id=str(slot_id))
        return {"success": True, "message": "Timetable slot removed."}


leave_service = LeaveHolidayTimetableService()

import os
import math
import datetime
import pandas as pd
from backend.core.config import Config
from backend.models.database import db
from backend.services.biometric_service import biometric_service
from backend.services.audit_service import audit_service
from backend.services.leave_service import leave_service

class AttendanceService:
    """Enterprise Attendance Lifecycle Engine with Check-In/Check-Out, Multi-Face, Geofencing, and Timetable."""

    @staticmethod
    def calculate_distance_meters(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
        """Computes Haversine distance in meters between two GPS coordinates."""
        r = 6371000.0  # Earth radius in meters
        phi1, phi2 = math.radians(lat1), math.radians(lat2)
        d_phi = math.radians(lat2 - lat1)
        d_lambda = math.radians(lng2 - lng1)
        a = math.sin(d_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
        return round(r * c, 1)

    @staticmethod
    def validate_geofence(lat, lng, rule: dict = None) -> dict:
        """Validates GPS coordinates against configured campus/office geofence."""
        rule = rule or AttendanceService.get_active_rule()
        if not rule.get("geofence_enabled"):
            return {"allowed": True, "geofence_enabled": False, "distance_meters": None}

        target_lat = rule.get("geofence_lat")
        target_lng = rule.get("geofence_lng")
        radius = float(rule.get("geofence_radius_meters") or 200)
        if target_lat is None or target_lng is None:
            return {"allowed": True, "geofence_enabled": True, "distance_meters": None, "note": "Geofence coordinates not set."}

        if lat is None or lng is None:
            return {
                "allowed": False,
                "geofence_enabled": True,
                "message": "GPS location is required for attendance check-in. Please allow location access.",
            }

        try:
            dist = AttendanceService.calculate_distance_meters(float(lat), float(lng), float(target_lat), float(target_lng))
        except (TypeError, ValueError):
            return {"allowed": False, "geofence_enabled": True, "message": "Invalid GPS coordinates provided."}

        if dist > radius:
            return {
                "allowed": False,
                "geofence_enabled": True,
                "distance_meters": dist,
                "radius_meters": radius,
                "message": f"Outside authorized campus/office zone ({dist:.0f}m away; max allowed {radius:.0f}m).",
            }
        return {"allowed": True, "geofence_enabled": True, "distance_meters": dist, "radius_meters": radius}

    @staticmethod
    def resolve_session_context(subject: str, category: str) -> tuple[str, str]:
        """Auto-fills subject/category from weekly timetable when subject is blank or 'auto'."""
        subj = (subject or "").strip()
        cat = (category or "").strip()
        if not subj or subj.lower() in ("auto", "auto-select", "general shift", "general"):
            current = leave_service.get_current_class()
            if current:
                return current["subject"], current["category"] or cat or "Classroom Lecture"
        return subj or "General", cat or "Classroom Lecture"

    @staticmethod
    def parse_time_str(time_str: str) -> datetime.time:
        """Parses times like '09:00 AM', '09:15', '17:00:00' into a datetime.time object."""
        if not time_str:
            return datetime.time(9, 0)
        time_str = time_str.strip()
        for fmt in ("%I:%M %p", "%I:%M:%S %p", "%H:%M", "%H:%M:%S", "%d-%m-%Y %I:%M %p"):
            try:
                return datetime.datetime.strptime(time_str, fmt).time()
            except ValueError:
                continue
        return datetime.time(9, 0)

    @staticmethod
    def get_active_rule() -> dict:
        """Fetches active attendance rule or returns standard defaults."""
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM attendance_rules WHERE is_active = 1 ORDER BY id DESC LIMIT 1")
            row = cur.fetchone()
            if row:
                return dict(row)
            return {
                "rule_name": "Standard Shift",
                "work_start_time": "09:00 AM",
                "late_threshold_time": "09:15 AM",
                "work_end_time": "05:00 PM",
                "min_attendance_percent": 75.0
            }

    def process_biometric_scan(self, image_b64: str, mode: str = "auto", subject: str = "General", category: str = "Classroom Lecture") -> dict:
        """Full biometric recognition pipeline:
        1. Evaluates liveness & anti-spoofing
        2. Extracts 128-d face embedding
        3. Identifies employee/student against DB
        4. Handles Check-In / Check-Out with duplicate suppression
        """
        try:
            img_bgr = biometric_service.decode_base64_image(image_b64)
            import cv2
            img_rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
        except Exception as e:
            return {"success": False, "status": "error", "message": f"Invalid image format: {str(e)}"}

        # 1. Anti-spoofing liveness check
        h, w = img_bgr.shape[:2]
        liveness = biometric_service.evaluate_liveness(img_rgb)
        if not liveness["face_detected"]:
            return {
                "success": False,
                "status": "no_face",
                "message": "No face detected in camera feed. Please position your face inside the frame.",
                "liveness": liveness,
                "image_size": {"width": w, "height": h}
            }

        if not liveness["is_sharp"]:
            return {
                "success": False,
                "status": "spoof_warning",
                "message": f"Anti-Spoof Alert: Blurry image or unnatural screen/print detected (Score: {liveness['blur_score']}).",
                "liveness": liveness,
                "image_size": {"width": w, "height": h}
            }

        # 2. Extract embedding
        embedding, face_box = biometric_service.extract_face_embedding(img_rgb)
        if embedding is None:
            return {
                "success": False,
                "status": "no_face",
                "message": "Could not compute facial biometrics. Ensure direct lighting.",
                "liveness": liveness,
                "image_size": {"width": w, "height": h}
            }

        # 3. Match against enrolled database
        matched_emp, confidence, distance = biometric_service.match_face(embedding)
        if not matched_emp:
            return {
                "success": False,
                "status": "unknown_person",
                "message": "Unknown Person: Face not enrolled in system. Please register first.",
                "distance": distance,
                "liveness": liveness,
                "bounding_box": face_box,
                "image_size": {"width": w, "height": h}
            }

        # 4. Mark or update attendance
        resolved_subject, resolved_category = self.resolve_session_context(subject, category)
        attendance_res = self.record_attendance_for_employee(
            employee_info=matched_emp,
            mode=mode,
            confidence=confidence,
            subject=resolved_subject,
            category=resolved_category
        )
        attendance_res["liveness"] = liveness
        attendance_res["bounding_box"] = face_box
        attendance_res["image_size"] = {"width": w, "height": h}
        attendance_res["subject"] = resolved_subject
        attendance_res["category"] = resolved_category
        return attendance_res

    def process_group_scan(self, image_b64: str, mode: str = "check_in", subject: str = "General", category: str = "Classroom Lecture") -> dict:
        """Multi-face classroom scanner: detects & marks every enrolled face in one image."""
        try:
            img_bgr = biometric_service.decode_base64_image(image_b64)
            import cv2
            img_rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
        except Exception as e:
            return {"success": False, "message": f"Invalid image format: {str(e)}"}

        h, w = img_bgr.shape[:2]
        matches = biometric_service.match_all_faces(img_rgb)
        if not matches:
            return {
                "success": False,
                "status": "no_face",
                "message": "No faces detected in the image. Try better lighting or a closer shot.",
                "faces": [],
                "summary": {"total_faces": 0, "matched": 0, "marked": 0, "already_marked": 0, "unknown": 0},
                "image_size": {"width": w, "height": h},
            }

        resolved_subject, resolved_category = self.resolve_session_context(subject, category)
        face_results = []
        matched_cnt = 0
        marked_cnt = 0
        already_cnt = 0
        unknown_cnt = 0

        for m in matches:
            if not m["matched"]:
                unknown_cnt += 1
                face_results.append({
                    "box": m["box"],
                    "matched": False,
                    "name": "Unknown",
                    "employee_code": None,
                    "confidence": 0.0,
                    "status": "unknown_person",
                    "action": "UNKNOWN",
                    "message": "Face not enrolled",
                })
                continue

            matched_cnt += 1
            emp = m["employee"]
            att_res = self.record_attendance_for_employee(
                employee_info=emp,
                mode=mode,
                confidence=m["confidence"],
                subject=resolved_subject,
                category=resolved_category,
            )
            action = att_res.get("action", "")
            if action in ("CHECK_IN", "CHECK_OUT"):
                marked_cnt += 1
            elif action in ("ALREADY_CHECKED_IN", "COMPLETED"):
                already_cnt += 1

            face_results.append({
                "box": m["box"],
                "matched": True,
                "name": emp["full_name"],
                "employee_code": emp["employee_code"],
                "department_name": emp.get("department_name"),
                "confidence": m["confidence"],
                "status": att_res.get("status"),
                "action": action,
                "shift_status": att_res.get("shift_status"),
                "message": att_res.get("message"),
            })

        return {
            "success": True,
            "status": "group_scan_complete",
            "message": f"Detected {len(matches)} face(s): {marked_cnt} newly marked, {already_cnt} already recorded, {unknown_cnt} unknown.",
            "faces": face_results,
            "subject": resolved_subject,
            "category": resolved_category,
            "image_size": {"width": w, "height": h},
            "summary": {
                "total_faces": len(matches),
                "matched": matched_cnt,
                "marked": marked_cnt,
                "already_marked": already_cnt,
                "unknown": unknown_cnt,
            },
        }

    def process_self_check_in(self, user: dict, image_b64: str, lat=None, lng=None, mode: str = "auto", subject: str = "General", category: str = "Mobile Self Check-In") -> dict:
        """Mobile self check-in combining GPS geofencing + liveness + 1:1 face verification."""
        emp_id = user.get("employee_id")
        if not emp_id:
            return {"success": False, "message": "No employee/student profile is linked to this account."}

        # 1. GPS Geofence check (if enabled by Admin)
        rule = self.get_active_rule()
        geo = self.validate_geofence(lat, lng, rule=rule)
        if not geo.get("allowed"):
            return {"success": False, "status": "outside_geofence", "geofence": geo, "message": geo.get("message")}

        # 2. Decode image & check liveness
        try:
            img_bgr = biometric_service.decode_base64_image(image_b64)
            import cv2
            img_rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
        except Exception as e:
            return {"success": False, "status": "error", "message": f"Invalid image format: {str(e)}"}

        liveness = biometric_service.evaluate_liveness(img_rgb)
        if not liveness["face_detected"]:
            return {"success": False, "status": "no_face", "liveness": liveness, "message": "No face detected. Position your face clearly in the camera."}
        if not liveness["is_sharp"]:
            return {"success": False, "status": "spoof_warning", "liveness": liveness, "message": f"Anti-Spoof Alert: Image too blurry (Score: {liveness['blur_score']})."}

        embedding, face_box = biometric_service.extract_face_embedding(img_rgb)
        if embedding is None:
            return {"success": False, "status": "no_face", "message": "Could not extract facial biometrics. Ensure good lighting."}

        # 3. 1:1 verification against logged-in employee's face embeddings
        matched, confidence, distance = biometric_service.verify_employee_face(emp_id, embedding)
        if not matched:
            return {
                "success": False,
                "status": "face_mismatch",
                "distance": distance,
                "message": "Face verification failed: captured face does not match your enrolled profile.",
            }

        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
                SELECT e.id as employee_id, e.employee_code, e.full_name, e.department_id,
                       e.designation_class, e.profile_photo_path, d.name as department_name
                FROM employees e
                LEFT JOIN departments d ON e.department_id = d.id
                WHERE e.id = ?
            """, (emp_id,))
            emp_row = cur.fetchone()
        if not emp_row:
            return {"success": False, "message": "Employee profile not found."}

        resolved_subject, resolved_category = self.resolve_session_context(subject, category)
        res = self.record_attendance_for_employee(
            employee_info=dict(emp_row),
            mode=mode,
            confidence=confidence,
            subject=resolved_subject,
            category=resolved_category,
        )
        res["geofence"] = geo
        res["liveness"] = liveness
        res["bounding_box"] = face_box
        res["image_size"] = {"width": img_bgr.shape[1], "height": img_bgr.shape[0]}
        return res

    def record_attendance_for_employee(self, employee_info: dict, mode: str = "auto", confidence: float = 1.0, 
                                       subject: str = "General", category: str = "Classroom Lecture") -> dict:
        """Handles check-in, check-out, duration calculation, and duplicate suppression."""
        now = datetime.datetime.now()
        date_dmy = now.strftime("%d-%m-%Y")
        date_iso = now.strftime("%Y-%m-%d")
        time_str = now.strftime("%I:%M:%S %p")
        now_full_str = now.strftime("%Y-%m-%d %H:%M:%S")

        emp_code = employee_info["employee_code"]
        emp_name = employee_info["full_name"]
        emp_id = employee_info.get("employee_id")

        rule = self.get_active_rule()
        late_threshold = self.parse_time_str(rule.get("late_threshold_time", "09:15 AM"))
        current_time_obj = now.time()

        shift_status = "Late" if current_time_obj > late_threshold else "On-Time"

        with db.get_connection() as conn:
            cur = conn.cursor()
            # Check if record already exists today (checking both DMY and ISO formats)
            cur.execute("""
                SELECT * FROM attendance
                WHERE (student_id = ? OR student_id = ?) AND (date = ? OR date = ?)
                ORDER BY id DESC LIMIT 1
            """, (emp_code, str(emp_code), date_dmy, date_iso))
            existing = cur.fetchone()

            if not existing:
                # Mode check: if explicitly requested check_out but no check_in exists
                if mode == "check_out":
                    return {
                        "success": False,
                        "status": "no_check_in",
                        "message": f"No Check-In record found for {emp_name} ({emp_code}) today.",
                        "employee": employee_info
                    }

                # Create new Check-In record
                cur.execute("""
                    INSERT INTO attendance (
                        student_id, name, date, time, status, created_at,
                        log_type, category, subject, shift_status,
                        check_in_time, check_out_time, duration_minutes,
                        confidence_score, verified_by
                    ) VALUES (?, ?, ?, ?, 'Present', ?, 'Check-In', ?, ?, ?, ?, NULL, 0, ?, 'face')
                """, (
                    emp_code, emp_name, date_dmy, time_str, now_full_str,
                    category, subject, shift_status,
                    time_str, confidence
                ))
                rec_id = cur.lastrowid
                conn.commit()

                # Sync to Excel
                self.sync_record_to_excel(emp_code, emp_name, date_dmy, time_str, subject, "Present")

                audit_service.log_action(
                    "ATTENDANCE_CHECK_IN",
                    entity_type="attendance",
                    entity_id=str(rec_id),
                    details=f"Checked In: {emp_name} ({emp_code}) at {time_str} - Status: {shift_status}"
                )

                return {
                    "success": True,
                    "status": "check_in_success",
                    "action": "CHECK_IN",
                    "message": f"Attendance Marked: {emp_name} checked in successfully at {time_str} ({shift_status}).",
                    "attendance_id": rec_id,
                    "check_in_time": time_str,
                    "shift_status": shift_status,
                    "employee": employee_info
                }

            # Record already exists for today
            existing_dict = dict(existing)
            check_in_time_str = existing_dict.get("check_in_time") or existing_dict.get("time")
            check_out_time_str = existing_dict.get("check_out_time")

            # Prevent rapid duplicate spamming within 60 seconds
            created_at_dt = None
            if existing_dict.get("created_at"):
                try:
                    created_at_dt = datetime.datetime.strptime(existing_dict["created_at"], "%Y-%m-%d %H:%M:%S")
                except Exception:
                    pass

            if created_at_dt and (now - created_at_dt).total_seconds() < 60 and not check_out_time_str:
                return {
                    "success": True,
                    "status": "already_marked",
                    "action": "ALREADY_CHECKED_IN",
                    "message": f"Already Marked: {emp_name} checked in at {check_in_time_str}.",
                    "attendance_id": existing_dict["id"],
                    "check_in_time": check_in_time_str,
                    "shift_status": existing_dict.get("shift_status", "On-Time"),
                    "employee": employee_info
                }

            # If check-out requested or auto mode with existing check-in
            if (mode in ("check_out", "auto")) and not check_out_time_str:
                # Calculate duration in minutes
                duration = 0
                try:
                    t_in = self.parse_time_str(check_in_time_str)
                    dt_in = datetime.datetime.combine(now.date(), t_in)
                    dt_out = now
                    if dt_out >= dt_in:
                        duration = int((dt_out - dt_in).total_seconds() / 60)
                except Exception:
                    duration = 0

                cur.execute("""
                    UPDATE attendance
                    SET check_out_time = ?, duration_minutes = ?, log_type = 'Check-Out'
                    WHERE id = ?
                """, (time_str, duration, existing_dict["id"]))
                conn.commit()

                hours, mins = divmod(duration, 60)
                dur_str = f"{hours}h {mins}m" if hours > 0 else f"{mins} mins"

                audit_service.log_action(
                    "ATTENDANCE_CHECK_OUT",
                    entity_type="attendance",
                    entity_id=str(existing_dict["id"]),
                    details=f"Checked Out: {emp_name} at {time_str}. Duration: {dur_str}"
                )

                return {
                    "success": True,
                    "status": "check_out_success",
                    "action": "CHECK_OUT",
                    "message": f"Check-Out Complete: {emp_name} checked out at {time_str}. Total time: {dur_str}.",
                    "attendance_id": existing_dict["id"],
                    "check_in_time": check_in_time_str,
                    "check_out_time": time_str,
                    "duration_minutes": duration,
                    "duration_formatted": dur_str,
                    "employee": employee_info
                }

            # If already both checked in and checked out
            return {
                "success": True,
                "status": "completed_today",
                "action": "COMPLETED",
                "message": f"Day Completed: {emp_name} checked in at {check_in_time_str} and checked out at {check_out_time_str}.",
                "attendance_id": existing_dict["id"],
                "check_in_time": check_in_time_str,
                "check_out_time": check_out_time_str,
                "employee": employee_info
            }

    @staticmethod
    def sync_record_to_excel(student_id, name, date_str, time_str, subject, status):
        """Maintains backward compatibility with Attendance/Attendance.xlsx."""
        try:
            excel_path = Config.EXCEL_ATTENDANCE_FILE
            os.makedirs(os.path.dirname(excel_path), exist_ok=True)
            new_row = {
                "Student ID": str(student_id),
                "Name": str(name),
                "Date": str(date_str),
                "Time": str(time_str),
                "Subject": str(subject),
                "Status": str(status)
            }
            if os.path.exists(excel_path):
                try:
                    df = pd.read_excel(excel_path)
                    df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)
                except Exception:
                    df = pd.DataFrame([new_row])
            else:
                df = pd.DataFrame([new_row])
            df.to_excel(excel_path, index=False)
        except Exception as e:
            print(f"[AttendanceService] Excel sync notice: {e}")

    @staticmethod
    def manual_mark_attendance(student_id: str, status: str, date_str: str = None, time_str: str = None, 
                               subject: str = "General", shift_status: str = "On-Time", actor: str = "Admin") -> dict:
        """Allows Teacher/Admin to manually mark or correct attendance."""
        now = datetime.datetime.now()
        if not date_str:
            date_str = now.strftime("%d-%m-%Y")
        if not time_str:
            time_str = now.strftime("%I:%M:%S %p")

        with db.get_connection() as conn:
            cur = conn.cursor()
            # Fetch employee details (including parent contact for Absent alert)
            cur.execute("SELECT * FROM employees WHERE employee_code = ? LIMIT 1", (student_id,))
            emp = cur.fetchone()
            emp_name = emp["full_name"] if emp else f"ID {student_id}"
            emp_dict = dict(emp) if emp else None

            # Check if record exists for this date
            cur.execute("SELECT id FROM attendance WHERE student_id = ? AND date = ? LIMIT 1", (student_id, date_str))
            existing = cur.fetchone()

            if existing:
                cur.execute("""
                    UPDATE attendance
                    SET status = ?, time = ?, shift_status = ?, verified_by = ?
                    WHERE id = ?
                """, (status, time_str, shift_status, f"manual_{actor}", existing["id"]))
                rec_id = existing["id"]
            else:
                cur.execute("""
                    INSERT INTO attendance (
                        student_id, name, date, time, status, created_at,
                        log_type, category, subject, shift_status,
                        check_in_time, confidence_score, verified_by
                    ) VALUES (?, ?, ?, ?, ?, ?, 'Manual', 'Lecture', ?, ?, ?, 1.0, ?)
                """, (
                    student_id, emp_name, date_str, time_str, status,
                    now.strftime("%Y-%m-%d %H:%M:%S"), subject, shift_status,
                    time_str if status == "Present" else None, f"manual_{actor}"
                ))
                rec_id = cur.lastrowid
            conn.commit()

        audit_service.log_action(
            "MANUAL_ATTENDANCE",
            username=actor,
            entity_type="attendance",
            entity_id=str(rec_id),
            details=f"Manually set {emp_name} ({student_id}) to {status} for {date_str}"
        )

        resp = {"success": True, "message": f"Attendance for {emp_name} set to {status}.", "attendance_id": rec_id}

        # Automatically notify parent/guardian whenever a student is marked Absent
        if status == "Absent" and emp_dict:
            from backend.services.parent_alert_service import parent_alert_service
            alert_res = parent_alert_service.send_absent_alert_for_employee(
                emp_dict,
                alert_date=date_str,
                subject=subject,
                actor=actor,
                force=False,
            )
            resp["parent_alert"] = alert_res
            if alert_res.get("status") == "sent":
                resp["message"] += " Parent notified!"
            elif alert_res.get("status") == "demo":
                resp["message"] += " Parent alert queued (demo mode)."
            elif alert_res.get("status") == "no_contact":
                resp["message"] += " (No parent phone/email on file — add one in Staff & Students.)"

        return resp

    @staticmethod
    def get_attendance_history(date_from: str = None, date_to: str = None, department_id: int = None,
                               search: str = None, status: str = None, limit: int = 100, offset: int = 0) -> dict:
        """Multi-field filter search for attendance records with pagination."""
        with db.get_connection() as conn:
            cur = conn.cursor()
            query = """
                SELECT a.*, e.id as emp_id, e.email, e.phone, e.designation_class,
                       d.name as department_name, e.profile_photo_path
                FROM attendance a
                LEFT JOIN employees e ON a.student_id = e.employee_code
                LEFT JOIN departments d ON e.department_id = d.id
                WHERE 1=1
            """
            params = []

            if date_from:
                # Support comparing dates in DB
                query += " AND (a.date >= ? OR a.created_at >= ?)"
                params.extend([date_from, date_from])
            if date_to:
                query += " AND (a.date <= ? OR a.created_at <= ?)"
                params.extend([date_to, f"{date_to} 23:59:59"])
            if department_id:
                query += " AND e.department_id = ?"
                params.append(department_id)
            if status:
                query += " AND a.status = ?"
                params.append(status)
            if search:
                query += " AND (a.name LIKE ? OR a.student_id LIKE ? OR e.email LIKE ?)"
                term = f"%{search}%"
                params.extend([term, term, term])

            # Count total matching (aliased subquery for PostgreSQL compatibility)
            count_query = f"SELECT COUNT(*) FROM ({query}) AS _count_sub"
            cur.execute(count_query, params)
            total_count = cur.fetchone()[0]

            query += " ORDER BY a.id DESC LIMIT ? OFFSET ?"
            params.extend([limit, offset])

            cur.execute(query, params)
            rows = [dict(r) for r in cur.fetchall()]

            return {
                "records": rows,
                "total": total_count,
                "limit": limit,
                "offset": offset
            }

    @staticmethod
    def get_student_attendance_records(employee_code: str, limit: int = 50) -> list:
        """Retrieves history specific to a single student/employee."""
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
                SELECT a.*, d.name as department_name
                FROM attendance a
                LEFT JOIN employees e ON a.student_id = e.employee_code
                LEFT JOIN departments d ON e.department_id = d.id
                WHERE a.student_id = ?
                ORDER BY a.id DESC LIMIT ?
            """, (str(employee_code), limit))
            return [dict(r) for r in cur.fetchall()]

attendance_service = AttendanceService()

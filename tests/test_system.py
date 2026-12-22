"""
Automated Test Suite for Enterprise Attendance Management System
Validates Security, Authentication, RBAC, Biometrics, Attendance Logic, and Exports.
"""
import os
import sys
import unittest
import json
import numpy as np
import cv2

# Add base directory to sys.path
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from backend.app import create_app
from backend.core.security import hash_password, verify_password, create_token, decode_token
from backend.services.biometric_service import biometric_service
from backend.services.attendance_service import attendance_service
from backend.services.report_service import report_service

class TestAttendanceSystem(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.client = cls.app.test_client()

    def test_01_security_hashing_and_jwt(self):
        """Test PBKDF2 password hashing and HMAC token lifecycle."""
        pwd = "SecretPassword@123"
        hashed = hash_password(pwd)
        self.assertTrue(verify_password(pwd, hashed))
        self.assertFalse(verify_password("WrongPassword", hashed))

        payload = {"id": 1, "username": "admin", "role": "admin"}
        token = create_token(payload)
        self.assertIsNotNone(token)
        decoded = decode_token(token)
        self.assertEqual(decoded["username"], "admin")
        self.assertEqual(decoded["role"], "admin")

    def test_02_auth_endpoints_and_rbac(self):
        """Test API authentication login and role protection."""
        # 1. Login with admin
        res = self.client.post("/api/auth/login", json={
            "username": "admin",
            "password": "Admin@123"
        })
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data["success"])
        admin_token = data["token"]

        # 2. Login with student (using student 8's individual password)
        res_stu = self.client.post("/api/auth/login", json={
            "username": "8",
            "password": "8@123"
        })
        self.assertEqual(res_stu.status_code, 200)
        student_token = res_stu.get_json()["token"]

        # 3. Test protected admin route with student token (should be 403 Forbidden)
        res_forbidden = self.client.get("/api/settings/audit-logs", headers={
            "Authorization": f"Bearer {student_token}"
        })
        self.assertEqual(res_forbidden.status_code, 403)

        # 4. Test protected admin route with admin token (should be 200 OK)
        res_ok = self.client.get("/api/settings/audit-logs", headers={
            "Authorization": f"Bearer {admin_token}"
        })
        self.assertEqual(res_ok.status_code, 200)

    def test_03_biometric_anti_spoofing_sharpness(self):
        """Test blur / Laplacian variance anti-spoofing check."""
        # High-frequency textured image (sharp)
        sharp_img = np.random.randint(0, 255, (300, 300, 3), dtype=np.uint8)
        is_sharp, score = biometric_service.check_sharpness(sharp_img)
        self.assertTrue(is_sharp)
        self.assertGreater(score, 60.0)

        # Uniform gray image (blurry / flat screen)
        flat_img = np.full((300, 300, 3), 128, dtype=np.uint8)
        is_sharp_flat, flat_score = biometric_service.check_sharpness(flat_img)
        self.assertFalse(is_sharp_flat)
        self.assertEqual(flat_score, 0.0)

    def test_04_biometric_ear_calculation(self):
        """Test Eye Aspect Ratio calculation for blink detection."""
        # Simulated open eye landmarks: 6 points
        open_eye = [
            (10, 20), # p1
            (15, 15), # p2
            (25, 15), # p3
            (30, 20), # p4
            (25, 25), # p5
            (15, 25)  # p6
        ]
        ear_open = biometric_service.calculate_ear(open_eye)
        self.assertGreater(ear_open, 0.25)

        # Simulated closed eye landmarks: vertical points almost touching
        closed_eye = [
            (10, 20), # p1
            (15, 20.2), # p2
            (25, 20.2), # p3
            (30, 20), # p4
            (25, 19.8), # p5
            (15, 19.8)  # p6
        ]
        ear_closed = biometric_service.calculate_ear(closed_eye)
        self.assertLess(ear_closed, 0.1)

    def test_05_employee_crud_and_legacy_sync(self):
        """Test employee profile creation and sync with students table."""
        # Login admin
        res = self.client.post("/api/auth/login", json={"username": "admin", "password": "Admin@123"})
        token = res.get_json()["token"]

        emp_code = f"TEST_{np.random.randint(10000, 99999)}"
        res_create = self.client.post("/api/employees", headers={"Authorization": f"Bearer {token}"}, json={
            "employee_code": emp_code,
            "full_name": "Test Engineer",
            "email": f"test_{emp_code}@domain.com",
            "designation_class": "Senior Analyst"
        })
        self.assertEqual(res_create.status_code, 201)
        created_data = res_create.get_json()
        emp_id = created_data["employee_id"]

        # Verify employee listed
        res_list = self.client.get(f"/api/employees?search={emp_code}", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(res_list.status_code, 200)
        self.assertEqual(len(res_list.get_json()["employees"]), 1)

    def test_06_attendance_check_in_and_check_out(self):
        """Test attendance marking, shift status, and duration calculation."""
        dyn_id = f"TEST_EMP_{np.random.randint(10000, 99999)}"
        emp_info = {
            "employee_id": 9999,
            "employee_code": dyn_id,
            "full_name": "Alex Mercer",
            "department_id": 1,
            "department_name": "Computer Science"
        }

        # First Check-In
        res1 = attendance_service.record_attendance_for_employee(emp_info, mode="check_in")
        self.assertTrue(res1["success"])
        self.assertIn(res1["action"], ("CHECK_IN", "ALREADY_CHECKED_IN"))

        # Subsequent Check-Out
        res2 = attendance_service.record_attendance_for_employee(emp_info, mode="check_out")
        self.assertTrue(res2["success"])
        self.assertIn(res2["action"], ("CHECK_OUT", "COMPLETED", "ALREADY_CHECKED_IN"))

    def test_07_export_generation(self):
        """Test Excel and CSV report exports."""
        excel_bytes, mime_excel, fname_excel = report_service.generate_export("daily", "excel")
        self.assertGreater(len(excel_bytes), 100)
        self.assertTrue(fname_excel.endswith(".xlsx"))

        csv_bytes, mime_csv, fname_csv = report_service.generate_export("daily", "csv")
        self.assertGreater(len(csv_bytes), 10)
        self.assertTrue(fname_csv.endswith(".csv"))

    def test_08_otp_login_and_forgot_password(self):
        """Test 2-step OTP login and 3-step forgot password OTP flows for Admin, Teacher, and Student."""
        from backend.models.database import db
        from backend.services.auth_service import auth_service

        suffix = np.random.randint(10000, 99999)
        temp_accounts = [
            (f"test_otp_admin_{suffix}", f"otp_admin_{suffix}@test.local", "InitAdmin@123", "admin"),
            (f"test_otp_teach_{suffix}", f"otp_teach_{suffix}@test.local", "InitTeach@123", "teacher_hr"),
            (f"test_otp_stud_{suffix}", f"otp_stud_{suffix}@test.local", "InitStud@123", "student_employee"),
        ]
        created_ids = []

        try:
            for uname, email, pwd, role in temp_accounts:
                res_u = auth_service.create_user(uname, email, pwd, role, actor_username="test_suite")
                self.assertTrue(res_u["success"], res_u)
                created_ids.append(res_u["user_id"])

                # 1. Wrong role should be rejected on login
                wrong_role = "student_employee" if role != "student_employee" else "admin"
                res_bad_role = self.client.post("/api/auth/login", json={
                    "username": uname, "password": pwd, "role": wrong_role, "require_otp": True
                })
                self.assertEqual(res_bad_role.status_code, 401)

                # 2. Request login OTP
                res_otp = self.client.post("/api/auth/login", json={
                    "username": uname, "password": pwd, "role": role, "require_otp": True
                })
                self.assertEqual(res_otp.status_code, 200)
                otp_data = res_otp.get_json()
                self.assertTrue(otp_data["otp_required"])
                self.assertIn("demo_otp", otp_data)
                cid = otp_data["challenge_id"]
                demo_otp = otp_data["demo_otp"]

                # 3. Resend cooldown enforced
                res_cd = self.client.post("/api/auth/login/resend-otp", json={"challenge_id": cid})
                self.assertEqual(res_cd.status_code, 429)

                # 4. Purpose separation: login challenge must fail on forgot-password verify
                res_cross = self.client.post("/api/auth/forgot-password/verify-otp", json={
                    "challenge_id": cid, "otp": demo_otp
                })
                self.assertEqual(res_cross.status_code, 400)

                # 5. Wrong OTP rejected
                res_wrong = self.client.post("/api/auth/login/verify-otp", json={
                    "challenge_id": cid, "otp": "000000" if demo_otp != "000000" else "111111"
                })
                self.assertEqual(res_wrong.status_code, 401)

                # 6. Correct OTP succeeds & returns usable access token
                res_verify = self.client.post("/api/auth/login/verify-otp", json={
                    "challenge_id": cid, "otp": demo_otp
                })
                self.assertEqual(res_verify.status_code, 200)
                login_token = res_verify.get_json()["token"]
                res_me = self.client.get("/api/auth/me", headers={"Authorization": f"Bearer {login_token}"})
                self.assertEqual(res_me.status_code, 200)

                # 7. Single-use: reusing login OTP fails
                res_reuse = self.client.post("/api/auth/login/verify-otp", json={
                    "challenge_id": cid, "otp": demo_otp
                })
                self.assertEqual(res_reuse.status_code, 401)

                # 8. Forgot Password Step 1: Request OTP
                res_fp = self.client.post("/api/auth/forgot-password/request-otp", json={
                    "identifier": uname, "role": role
                })
                self.assertEqual(res_fp.status_code, 200)
                fp_data = res_fp.get_json()
                fp_cid = fp_data["challenge_id"]
                fp_otp = fp_data["demo_otp"]

                # 9. Forgot Password Step 2: Verify OTP
                res_fp_v = self.client.post("/api/auth/forgot-password/verify-otp", json={
                    "challenge_id": fp_cid, "otp": fp_otp
                })
                self.assertEqual(res_fp_v.status_code, 200)
                reset_token = res_fp_v.get_json()["reset_token"]

                # 10. Reset token MUST NOT work as a Bearer access token
                res_bad_bearer = self.client.get("/api/auth/me", headers={"Authorization": f"Bearer {reset_token}"})
                self.assertEqual(res_bad_bearer.status_code, 401)

                # 11. Forgot Password Step 3: Reset Password
                new_pwd = f"ResetPass@{suffix}"
                res_reset = self.client.post("/api/auth/forgot-password/reset", json={
                    "reset_token": reset_token,
                    "new_password": new_pwd,
                    "confirm_password": new_pwd
                })
                self.assertEqual(res_reset.status_code, 200)

                # 12. Reset token cannot be reused
                res_reset_reuse = self.client.post("/api/auth/forgot-password/reset", json={
                    "reset_token": reset_token,
                    "new_password": "AnotherPassword@1",
                    "confirm_password": "AnotherPassword@1"
                })
                self.assertEqual(res_reset_reuse.status_code, 400)

                # 13. Login works with new password & fails with old password
                res_old = self.client.post("/api/auth/login", json={"username": uname, "password": pwd})
                self.assertEqual(res_old.status_code, 401)
                res_new = self.client.post("/api/auth/login", json={"username": uname, "password": new_pwd})
                self.assertEqual(res_new.status_code, 200)

            # 14. Max attempts lockout check
            u0, _, _, r0 = temp_accounts[0]
            res_lock_req = self.client.post("/api/auth/forgot-password/request-otp", json={"identifier": u0, "role": r0})
            lock_cid = res_lock_req.get_json()["challenge_id"]
            lock_otp = res_lock_req.get_json()["demo_otp"]
            wrong_code = "000000" if lock_otp != "000000" else "111111"
            for _ in range(5):
                r_attempt = self.client.post("/api/auth/forgot-password/verify-otp", json={
                    "challenge_id": lock_cid, "otp": wrong_code
                })
                self.assertEqual(r_attempt.status_code, 400)
            r_after_lock = self.client.post("/api/auth/forgot-password/verify-otp", json={
                "challenge_id": lock_cid, "otp": lock_otp
            })
            self.assertEqual(r_after_lock.status_code, 400)
        finally:
            if created_ids:
                with db.get_connection() as conn:
                    cur = conn.cursor()
                    placeholders = ",".join("?" for _ in created_ids)
                    cur.execute(f"DELETE FROM otp_challenges WHERE user_id IN ({placeholders})", created_ids)
                    cur.execute(f"DELETE FROM users WHERE id IN ({placeholders})", created_ids)
                    cur.execute(f"DELETE FROM audit_logs WHERE user_id IN ({placeholders})", created_ids)
                    conn.commit()

    def test_09_all_new_features_end_to_end(self):
        """Test Leaves, Holidays, Timetable, Geofencing, SMTP, Calendar, PDF, Group Scan, Alerts, and PWA."""
        import datetime
        from backend.models.database import db
        from backend.services.attendance_service import attendance_service

        # Admin & Student tokens
        admin_token = self.client.post("/api/auth/login", json={"username": "admin", "password": "Admin@123"}).get_json()["token"]
        stu_token = self.client.post("/api/auth/login", json={"username": "EMP001", "password": "Student@123"}).get_json()["token"]
        adm_h = {"Authorization": f"Bearer {admin_token}"}
        stu_h = {"Authorization": f"Bearer {stu_token}"}

        created_leave_ids = []
        created_holiday_ids = []
        created_tt_ids = []

        try:
            # 1. Health check includes DB backend & SMTP status
            h = self.client.get("/api/health").get_json()
            self.assertEqual(h["status"], "healthy")
            self.assertIn("database_backend", h)
            self.assertIn("smtp_configured", h)

            # 2. PWA files served with correct MIME types
            self.assertEqual(self.client.get("/manifest.json").status_code, 200)
            sw_res = self.client.get("/sw.js")
            self.assertEqual(sw_res.status_code, 200)
            self.assertEqual(sw_res.headers.get("Service-Worker-Allowed"), "/")
            self.assertEqual(self.client.get("/static/icons/icon-192.png").status_code, 200)

            # 3. Leave Management: student applies, admin approves
            r_lv = self.client.post("/api/leaves", headers=stu_h, json={
                "start_date": "2026-12-20",
                "end_date": "2026-12-21",
                "leave_type": "Medical",
                "reason": "Automated test leave"
            })
            self.assertEqual(r_lv.status_code, 201, r_lv.get_json())
            leave_id = r_lv.get_json()["leave_id"]
            created_leave_ids.append(leave_id)

            r_rev = self.client.put(f"/api/leaves/{leave_id}/review", headers=adm_h, json={"decision": "Approved"})
            self.assertEqual(r_rev.status_code, 200)

            # Student cannot approve leaves
            r_forb = self.client.put(f"/api/leaves/{leave_id}/review", headers=stu_h, json={"decision": "Rejected"})
            self.assertEqual(r_forb.status_code, 403)

            # 4. Holiday Calendar: admin adds & lists
            r_hol = self.client.post("/api/holidays", headers=adm_h, json={
                "holiday_date": "2026-12-25",
                "name": "Test Winter Holiday"
            })
            self.assertEqual(r_hol.status_code, 201, r_hol.get_json())
            hol_id = r_hol.get_json()["holiday_id"]
            created_holiday_ids.append(hol_id)
            self.assertEqual(self.client.get("/api/holidays", headers=stu_h).status_code, 200)

            # 5. Timetable: add slot matching current time and check /current
            now = datetime.datetime.now()
            start_t = (now - datetime.timedelta(minutes=5)).strftime("%H:%M")
            end_t = (now + datetime.timedelta(minutes=25)).strftime("%H:%M")
            if end_t > start_t:
                r_tt = self.client.post("/api/timetable", headers=adm_h, json={
                    "day_of_week": now.weekday(),
                    "start_time": start_t,
                    "end_time": end_t,
                    "subject": "UnitTest Algorithms",
                    "category": "Lab Session",
                    "room": "Lab 1"
                })
                self.assertEqual(r_tt.status_code, 201)
                created_tt_ids.append(r_tt.get_json()["slot_id"])
                r_cur = self.client.get("/api/timetable/current", headers=adm_h).get_json()
                self.assertIsNotNone(r_cur["current_class"])
                self.assertEqual(r_cur["current_class"]["subject"], "UnitTest Algorithms")

            # 6. Geofence Haversine math & validation
            rule = {"geofence_enabled": 1, "geofence_lat": 12.9716, "geofence_lng": 77.5946, "geofence_radius_meters": 200}
            self.assertTrue(attendance_service.validate_geofence(12.9717, 77.5947, rule=rule)["allowed"])
            self.assertFalse(attendance_service.validate_geofence(13.0500, 77.6500, rule=rule)["allowed"])
            self.assertFalse(attendance_service.validate_geofence(None, None, rule=rule)["allowed"])

            # 7. SMTP & Security status endpoints (never expose password)
            r_smtp = self.client.get("/api/settings/smtp", headers=adm_h)
            self.assertEqual(r_smtp.status_code, 200)
            self.assertNotIn("smtp_password", r_smtp.get_json()["smtp"])
            r_sec = self.client.get("/api/settings/security-status", headers=adm_h)
            self.assertEqual(r_sec.status_code, 200)
            self.assertIn("allow_default_student_password", r_sec.get_json()["security"])

            # 8. Calendar Heatmap shows Holiday & Approved Leave
            r_cal = self.client.get("/api/reports/calendar?month=2026-12", headers=stu_h)
            self.assertEqual(r_cal.status_code, 200)
            cal = r_cal.get_json()["calendar"]
            day_map = {d["date"]: d["status"] for d in cal["days"]}
            self.assertEqual(day_map.get("2026-12-25"), "holiday")
            self.assertEqual(day_map.get("2026-12-20"), "leave")

            # 9. Valid PDF exports (admin + student personal PDF)
            r_pdf = self.client.get("/api/reports/export?format=pdf&type=daily", headers=adm_h)
            self.assertEqual(r_pdf.status_code, 200)
            self.assertTrue(r_pdf.data.startswith(b"%PDF-1.4"))
            r_mypdf = self.client.get("/api/reports/my-pdf?month=2026-12", headers=stu_h)
            self.assertEqual(r_mypdf.status_code, 200)
            self.assertTrue(r_mypdf.data.startswith(b"%PDF-1.4"))

            # 10. Multi-face group scan handles blank image cleanly
            import base64
            blank = np.full((240, 320, 3), 200, dtype=np.uint8)
            _, enc = cv2.imencode(".jpg", blank)
            b64 = base64.b64encode(enc.tobytes()).decode("utf-8")
            r_grp = self.client.post("/api/attendance/scan-group", headers=adm_h, json={"image": b64})
            self.assertEqual(r_grp.status_code, 200)
            self.assertEqual(r_grp.get_json()["summary"]["total_faces"], 0)

            # 11. Low-attendance alerts endpoint works
            r_al = self.client.post("/api/reports/send-low-attendance-alerts", headers=adm_h, json={"threshold": 75})
            self.assertEqual(r_al.status_code, 200)
            self.assertTrue(r_al.get_json()["success"])
        finally:
            with db.get_connection() as conn:
                cur = conn.cursor()
                for lid in created_leave_ids:
                    cur.execute("DELETE FROM leaves WHERE id = ?", (lid,))
                for hid in created_holiday_ids:
                    cur.execute("DELETE FROM holidays WHERE id = ?", (hid,))
                for tid in created_tt_ids:
                    cur.execute("DELETE FROM timetable WHERE id = ?", (tid,))
                cur.execute("DELETE FROM notifications WHERE message LIKE '%UnitTest%' OR title LIKE '%Test Winter Holiday%' OR message LIKE '%Automated test leave%' OR title = 'Low Attendance Warning'")
                conn.commit()

    def test_10_email_and_phone_auth_and_sms_otp(self):
        """Test login & forgot-password OTP authentication using email and phone number (with SMS channel)."""
        from backend.models.database import db
        from backend.services.auth_service import auth_service

        suffix = np.random.randint(10000, 99999)
        uname = f"test_ep_{suffix}"
        email = f"ep_{suffix}@example.com"
        phone_stored = f"+9198765{suffix}"
        phone_local = f"98765{suffix}"
        pwd = f"EmailPhone@{suffix}"
        uid = None

        try:
            res_u = auth_service.create_user(uname, email, pwd, "teacher_hr", actor_username="test_suite", phone=phone_stored)
            self.assertTrue(res_u["success"], res_u)
            uid = res_u["user_id"]

            # 1. Login with Email + Email OTP
            r_em = self.client.post("/api/auth/login", json={
                "username": email.upper(),
                "password": pwd,
                "require_otp": True,
                "channel": "email",
            })
            self.assertEqual(r_em.status_code, 200, r_em.get_json())
            em_data = r_em.get_json()
            self.assertEqual(em_data["channel"], "email")
            self.assertTrue(em_data["available_channels"]["email"])
            self.assertTrue(em_data["available_channels"]["sms"])
            r_em_v = self.client.post("/api/auth/login/verify-otp", json={
                "challenge_id": em_data["challenge_id"],
                "otp": em_data["demo_otp"],
            })
            self.assertEqual(r_em_v.status_code, 200)
            token = r_em_v.get_json()["token"]

            # 2. Login with local 10-digit Phone Number (no +91) + SMS OTP
            r_ph = self.client.post("/api/auth/login", json={
                "username": phone_local,
                "password": pwd,
                "require_otp": True,
                "channel": "sms",
            })
            self.assertEqual(r_ph.status_code, 200, r_ph.get_json())
            ph_data = r_ph.get_json()
            self.assertEqual(ph_data["channel"], "sms")
            self.assertIn("****", ph_data["masked_phone"])
            r_ph_v = self.client.post("/api/auth/login/verify-otp", json={
                "challenge_id": ph_data["challenge_id"],
                "otp": ph_data["demo_otp"],
            })
            self.assertEqual(r_ph_v.status_code, 200)

            # 3. Forgot password using formatted phone number (+91 98765-xxxxx) & SMS OTP
            formatted_phone = f"+91 98765-{suffix}"
            r_fp = self.client.post("/api/auth/forgot-password/request-otp", json={
                "identifier": formatted_phone,
                "channel": "sms",
            })
            self.assertEqual(r_fp.status_code, 200, r_fp.get_json())
            self.assertEqual(r_fp.get_json()["channel"], "sms")

            # 4. Update own email & phone via /api/auth/me/contact
            new_phone = f"+9191234{suffix}"
            r_upd = self.client.put("/api/auth/me/contact", headers={"Authorization": f"Bearer {token}"}, json={
                "email": f"new_{email}",
                "phone": new_phone,
            })
            self.assertEqual(r_upd.status_code, 200, r_upd.get_json())
            me = self.client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).get_json()["user"]
            self.assertEqual(me["email"], f"new_{email}")
            self.assertEqual(me["phone"], new_phone)

            # 5. Admin SMS settings endpoint never leaks auth_token
            adm_token = self.client.post("/api/auth/login", json={"username": "admin", "password": "Admin@123"}).get_json()["token"]
            r_sms = self.client.get("/api/settings/sms", headers={"Authorization": f"Bearer {adm_token}"})
            self.assertEqual(r_sms.status_code, 200)
            self.assertNotIn("auth_token", r_sms.get_json()["sms"])

            # 6. Health check reports sms_configured
            self.assertIn("sms_configured", self.client.get("/api/health").get_json())
        finally:
            if uid:
                with db.get_connection() as conn:
                    cur = conn.cursor()
                    cur.execute("DELETE FROM otp_challenges WHERE user_id = ?", (uid,))
                    cur.execute("DELETE FROM audit_logs WHERE user_id = ?", (uid,))
                    cur.execute("DELETE FROM users WHERE id = ?", (uid,))
                    conn.commit()

    def test_11_parent_absent_alerts_and_contacts(self):
        """Test saving parent contacts, auto-alert on Absent mark, leave/holiday exclusion, dedup & RBAC."""
        from backend.models.database import db

        adm_token = self.client.post("/api/auth/login", json={"username": "admin", "password": "Admin@123"}).get_json()["token"]
        stu_token = self.client.post("/api/auth/login", json={"username": "EMP001", "password": "Student@123"}).get_json()["token"]
        adm_h = {"Authorization": f"Bearer {adm_token}"}
        stu_h = {"Authorization": f"Bearer {stu_token}"}

        suffix = np.random.randint(10000, 99999)
        code = f"TEST_PA_{suffix}"
        parent_phone = f"+9199887{suffix}"
        parent_email = f"parent_{suffix}@example.com"
        emp_id = None
        leave_id = None
        hol_id = None

        try:
            # 1. Create student with parent contact details
            r_c = self.client.post("/api/employees", headers=adm_h, json={
                "employee_code": code,
                "full_name": "Parent Alert Test Student",
                "email": f"stu_{suffix}@example.com",
                "parent_name": "Mr. Test Guardian",
                "parent_phone": parent_phone,
                "parent_email": parent_email,
            })
            self.assertEqual(r_c.status_code, 201, r_c.get_json())
            emp_id = r_c.get_json()["employee_id"]

            # 2. Update parent contact & verify returned
            r_u = self.client.put(f"/api/employees/{emp_id}", headers=adm_h, json={
                "parent_name": "Mrs. Updated Guardian",
                "parent_phone": parent_phone,
                "parent_email": parent_email,
            })
            self.assertEqual(r_u.status_code, 200)
            emp_get = self.client.get(f"/api/employees/{emp_id}", headers=adm_h).get_json()["employee"]
            self.assertEqual(emp_get["parent_name"], "Mrs. Updated Guardian")
            self.assertEqual(emp_get["parent_phone"], parent_phone)

            # 3. Marking Absent manually auto-triggers parent alert
            r_mark = self.client.post("/api/attendance/manual-mark", headers=adm_h, json={
                "student_id": code,
                "status": "Absent",
                "date": "19-12-2026",
                "subject": "Math"
            })
            self.assertEqual(r_mark.status_code, 200)
            pa = r_mark.get_json().get("parent_alert")
            self.assertIsNotNone(pa)
            self.assertIn(pa["status"], ("demo", "sent"))
            self.assertIn("Mrs. Updated Guardian", pa["message"])
            self.assertIn("ABSENT", pa["message"])

            # 4. Duplicate prevention on bulk send for same date
            r_bulk = self.client.post("/api/parent-alerts/send-absent", headers=adm_h, json={"date": "2026-12-19"})
            self.assertEqual(r_bulk.status_code, 200)
            self.assertGreaterEqual(r_bulk.get_json()["skipped_count"], 1)

            # 5. Logs endpoint records the alert
            r_logs = self.client.get("/api/parent-alerts/logs?date=2026-12-19", headers=adm_h)
            self.assertEqual(r_logs.status_code, 200)
            self.assertTrue(any(l["student_code"] == code for l in r_logs.get_json()["logs"]))

            # 6. Approved leave excludes student from absent preview
            r_lv = self.client.post("/api/leaves", headers=adm_h, json={
                "employee_id": emp_id,
                "start_date": "2026-12-22",
                "end_date": "2026-12-22",
                "leave_type": "Medical",
                "reason": "Test exclusion",
            })
            leave_id = r_lv.get_json()["leave_id"]
            self.client.put(f"/api/leaves/{leave_id}/review", headers=adm_h, json={"decision": "Approved"})
            prev_lv = self.client.get("/api/parent-alerts/absent?date=2026-12-22", headers=adm_h).get_json()
            self.assertFalse(any(s["employee_code"] == code for s in prev_lv["absent_students"]))

            # 7. Holiday skips all absent alerts
            r_hol = self.client.post("/api/holidays", headers=adm_h, json={
                "holiday_date": "2026-12-26",
                "name": "Test Parent Alert Holiday",
            })
            hol_id = r_hol.get_json()["holiday_id"]
            prev_hol = self.client.get("/api/parent-alerts/absent?date=2026-12-26", headers=adm_h).get_json()
            self.assertTrue(prev_hol["is_holiday"])
            self.assertEqual(prev_hol["total_absent"], 0)

            # 8. RBAC: student cannot access parent alerts API
            self.assertEqual(self.client.get("/api/parent-alerts/absent", headers=stu_h).status_code, 403)
            self.assertEqual(self.client.post("/api/parent-alerts/send-absent", headers=stu_h, json={}).status_code, 403)
        finally:
            with db.get_connection() as conn:
                cur = conn.cursor()
                if leave_id:
                    cur.execute("DELETE FROM leaves WHERE id = ?", (leave_id,))
                if hol_id:
                    cur.execute("DELETE FROM holidays WHERE id = ?", (hol_id,))
                if emp_id:
                    cur.execute("DELETE FROM parent_alert_logs WHERE employee_id = ?", (emp_id,))
                    cur.execute("DELETE FROM attendance WHERE student_id = ?", (code,))
                    cur.execute("DELETE FROM students WHERE student_id = ?", (code,))
                    cur.execute("DELETE FROM users WHERE username = ?", (code,))
                    cur.execute("DELETE FROM employees WHERE id = ?", (emp_id,))
                cur.execute("DELETE FROM notifications WHERE message LIKE ? OR title LIKE ?", (f"%{code}%", "%Parent Alert Test Student%"))
                conn.commit()

    def test_12_postgres_compat_adapter(self):
        """Verify PostgreSQL SQL translation, row wrapper, connection lifecycle, and schema completeness."""
        import os
        from backend.models.database import _translate_sql_for_postgres, _CompatRow, _PostgresConnection

        # 1. Placeholder translation preserves '?' inside string literals
        sql, ret = _translate_sql_for_postgres("SELECT * FROM users WHERE note = 'why?' AND username = ? AND email LIKE ?")
        self.assertFalse(ret)
        self.assertEqual(sql, "SELECT * FROM users WHERE note = 'why?' AND username = %s AND email LIKE %s")

        # 2. INSERT adds RETURNING id (and serial_no for students, skips email_config/sms_config & ON CONFLICT DO NOTHING)
        sql_u, ret_u = _translate_sql_for_postgres("INSERT INTO users (username) VALUES (?)")
        self.assertTrue(ret_u)
        self.assertTrue(sql_u.endswith("RETURNING id"))

        sql_s, ret_s = _translate_sql_for_postgres("INSERT INTO students (student_id, name) VALUES (?, ?)")
        self.assertTrue(ret_s)
        self.assertTrue(sql_s.endswith("RETURNING serial_no"))

        sql_ign, ret_ign = _translate_sql_for_postgres("INSERT INTO students (student_id, name) VALUES (?, ?) ON CONFLICT(student_id) DO NOTHING")
        self.assertFalse(ret_ign)
        self.assertNotIn("RETURNING", sql_ign)

        sql_ec, ret_ec = _translate_sql_for_postgres("INSERT INTO email_config (id, smtp_host) VALUES (1, ?)")
        self.assertFalse(ret_ec)

        # 3. COLLATE NOCASE & INSERT OR IGNORE translation
        sql_nc, _ = _translate_sql_for_postgres("SELECT id FROM users WHERE u.email = ? COLLATE NOCASE")
        self.assertIn("LOWER(u.email) = LOWER(%s)", sql_nc)
        sql_oi, ret_oi = _translate_sql_for_postgres("INSERT OR IGNORE INTO departments (name) VALUES (?)")
        self.assertFalse(ret_oi)
        self.assertIn("ON CONFLICT DO NOTHING", sql_oi)

        # 4. _CompatRow supports both dict key and positional indexing
        row = _CompatRow(["id", "username"], (42, "admin"))
        self.assertEqual(row["id"], 42)
        self.assertEqual(row[0], 42)
        self.assertEqual(row["username"], "admin")
        self.assertEqual(row[1], "admin")
        self.assertEqual(dict(row), {"id": 42, "username": "admin"})

        # 5. _PostgresConnection commits on clean exit, rolls back on error, always closes
        class FakeRawConn:
            def __init__(self):
                self.committed = False
                self.rolled_back = False
                self.closed = False
            def commit(self): self.committed = True
            def rollback(self): self.rolled_back = True
            def close(self): self.closed = True

        rc1 = FakeRawConn()
        with _PostgresConnection(rc1):
            pass
        self.assertTrue(rc1.committed and rc1.closed and not rc1.rolled_back)

        rc2 = FakeRawConn()
        with self.assertRaises(RuntimeError):
            with _PostgresConnection(rc2):
                raise RuntimeError("boom")
        self.assertTrue(rc2.rolled_back and rc2.closed and not rc2.committed)

        # 6. postgres_schema.sql includes every required table
        schema_path = os.path.join(BASE_DIR, "backend", "models", "postgres_schema.sql")
        with open(schema_path, "r", encoding="utf-8") as f:
            schema_txt = f.read()
        for tbl in (
            "departments", "employees", "users", "students", "attendance",
            "face_embeddings", "attendance_rules", "leaves", "holidays",
            "timetable", "audit_logs", "notifications", "otp_challenges",
            "email_config", "sms_config", "parent_alert_logs"
        ):
            self.assertIn(f"CREATE TABLE IF NOT EXISTS {tbl}", schema_txt)

    def test_13_placeholder_email_otp_fallback(self):
        """Ensure placeholder emails like admin@attendance.studio route OTP to configured admin/SMTP inbox."""
        from unittest.mock import patch
        from backend.services.otp_service import send_otp_email

        captured = {}

        def fake_send(to_email, subject, plain_body, html_body=None, attachments=None):
            captured["to"] = to_email
            captured["subject"] = subject
            captured["body"] = plain_body
            return True, "sent"

        fake_cfg = {"configured": True, "smtp_user": "realadmin@gmail.com"}
        with patch("backend.services.otp_service.email_service.get_effective_config", return_value=fake_cfg), \
             patch("backend.services.otp_service.email_service.send_email", side_effect=fake_send):
            sent, ch, used_email, used_fb, _ = send_otp_email("admin@attendance.studio", "123456", "login", "admin", "admin")
            self.assertTrue(sent)
            self.assertEqual(ch, "email")
            self.assertEqual(used_email, "realadmin@gmail.com")
            self.assertTrue(used_fb)
            self.assertEqual(captured["to"], "realadmin@gmail.com")
            self.assertIn("placeholder", captured["body"])

            # Real user email must NOT be redirected
            sent2, _, used_email2, used_fb2, _ = send_otp_email("student.real@gmail.com", "654321", "login", "Real Student", "student_employee")
            self.assertTrue(sent2)
            self.assertEqual(used_email2, "student.real@gmail.com")
            self.assertFalse(used_fb2)

    def test_14_https_email_providers_and_smtp_diagnostics(self):
        """Verify Brevo/Resend HTTPS API dispatch (for Render Free Tier) and friendly SMTP error diagnostics."""
        import smtplib
        import socket
        from unittest.mock import patch, MagicMock
        from backend.core.config import Config
        from backend.services.email_service import email_service, _friendly_smtp_error

        # 1. Friendly diagnostics never leak secrets
        self.assertIn("App Password", _friendly_smtp_error(smtplib.SMTPAuthenticationError(535, b"Bad credentials")))
        self.assertIn("Render Free Tier", _friendly_smtp_error(socket.timeout("timed out")))

        # 2. Brevo HTTPS API path
        fake_resp = MagicMock()
        fake_resp.status = 201
        fake_resp.__enter__.return_value = fake_resp
        fake_resp.__exit__.return_value = False
        with patch.object(Config, "BREVO_API_KEY", "xkeysib-test"), \
             patch.object(Config, "RESEND_API_KEY", ""), \
             patch.object(Config, "SMTP_USER", "owner@gmail.com"), \
             patch("backend.services.email_service.urllib.request.urlopen", return_value=fake_resp) as mock_open:
            cfg = email_service.get_effective_config()
            self.assertEqual(cfg["source"], "brevo_api")
            ok, msg = email_service.send_email("to@gmail.com", "Test", "Hello")
            self.assertTrue(ok)
            self.assertEqual(msg, "sent")
            req = mock_open.call_args[0][0]
            self.assertEqual(req.full_url, "https://api.brevo.com/v3/smtp/email")

        # 3. Resend HTTPS API path
        with patch.object(Config, "BREVO_API_KEY", ""), \
             patch.object(Config, "RESEND_API_KEY", "re_test_key"), \
             patch("backend.services.email_service.urllib.request.urlopen", return_value=fake_resp) as mock_open:
            cfg = email_service.get_effective_config()
            self.assertEqual(cfg["source"], "resend_api")
            ok, msg = email_service.send_email("to@gmail.com", "Test", "Hello")
            self.assertTrue(ok)
            req = mock_open.call_args[0][0]
            self.assertEqual(req.full_url, "https://api.resend.com/emails")

    def test_15_fast2sms_and_twilio_error_diagnostics(self):
        """Verify Fast2SMS India HTTPS dispatch, 10-digit normalization, and clear Twilio error messages."""
        import io
        import json
        import urllib.error
        from unittest.mock import patch, MagicMock
        from backend.core.config import Config
        from backend.services.sms_service import sms_service, indian_10_digit_phone

        # 1. Phone normalization for Fast2SMS
        self.assertEqual(indian_10_digit_phone("+918317436217"), "8317436217")
        self.assertEqual(indian_10_digit_phone("91 83174-36217"), "8317436217")
        self.assertEqual(indian_10_digit_phone("08317436217"), "8317436217")
        self.assertEqual(indian_10_digit_phone("8317436217"), "8317436217")
        self.assertEqual(indian_10_digit_phone("+17372508034"), "")

        # 2. Fast2SMS success path (takes precedence over Twilio when set)
        fake_resp = MagicMock()
        fake_resp.status = 200
        fake_resp.read.return_value = json.dumps({"return": True, "request_id": "req123", "message": ["SMS sent successfully."]}).encode("utf-8")
        fake_resp.__enter__.return_value = fake_resp
        fake_resp.__exit__.return_value = False
        with patch.object(Config, "FAST2SMS_API_KEY", "f2s-test-key"), \
             patch("backend.services.sms_service.urllib.request.urlopen", return_value=fake_resp) as mock_open:
            cfg = sms_service.get_effective_config()
            self.assertEqual(cfg["provider"], "fast2sms")
            ok, msg = sms_service.send_sms("+918317436217", "Your OTP is 123456")
            self.assertTrue(ok)
            self.assertEqual(msg, "sent")
            req = mock_open.call_args[0][0]
            self.assertEqual(req.full_url, "https://www.fast2sms.com/dev/bulkV2")
            self.assertEqual(req.headers.get("Authorization"), "f2s-test-key")
            body_json = json.loads(req.data.decode("utf-8"))
            self.assertEqual(body_json["route"], "q")
            self.assertEqual(body_json["numbers"], "8317436217")

            # Reject non-Indian number cleanly
            ok_bad, msg_bad = sms_service.send_sms("+17372508034", "Hi")
            self.assertFalse(ok_bad)
            self.assertIn("10-digit Indian", msg_bad)

        # 3. Twilio HTTP 400 JSON error parsing
        err_payload = json.dumps({"code": 572006, "message": "Invalid template name."}).encode("utf-8")
        http_err = urllib.error.HTTPError("https://api.twilio.com", 400, "Bad Request", {}, io.BytesIO(err_payload))
        with patch.object(Config, "FAST2SMS_API_KEY", ""), \
             patch.object(Config, "TWILIO_ACCOUNT_SID", "AC123"), \
             patch.object(Config, "TWILIO_AUTH_TOKEN", "tok"), \
             patch.object(Config, "TWILIO_FROM_NUMBER", "+17372508034"), \
             patch("backend.services.sms_service.urllib.request.urlopen", side_effect=http_err):
            ok_tw, msg_tw = sms_service.send_sms("+918317436217", "Hi")
            self.assertFalse(ok_tw)
            self.assertIn("572006", msg_tw)
            self.assertIn("Invalid template name", msg_tw)

    def test_16_remember_me_and_token_revocation(self):
        """Verify 30d/7d trusted-device JWT lifetimes, logout-all revocation, and password-change rotation."""
        import time
        from backend.core.security import decode_token
        from backend.models.database import db
        from backend.services.auth_service import auth_service

        # 1. Admin remember_me=True -> 7 days (168h); remember_me=False -> 24h
        adm_rem = self.client.post("/api/auth/login", json={
            "username": "admin", "password": "Admin@123", "remember_me": True
        }).get_json()
        self.assertTrue(adm_rem["success"])
        self.assertEqual(adm_rem["expires_in_hours"], 7 * 24)
        p_adm = decode_token(adm_rem["token"])
        self.assertAlmostEqual(p_adm["exp"] - int(time.time()), 7 * 24 * 3600, delta=15)

        adm_short = self.client.post("/api/auth/login", json={
            "username": "admin", "password": "Admin@123", "remember_me": False
        }).get_json()
        self.assertEqual(adm_short["expires_in_hours"], 24)

        # 2. Student/teacher remember_me=True -> 30 days (720h) using a temporary test student
        uname = "TEST_REM_99"
        create_res = auth_service.create_user(uname, "rem99@test.local", "OldPass@123", "student_employee", actor_username="admin")
        self.assertTrue(create_res["success"])
        uid = create_res["user_id"]
        try:
            st_login = self.client.post("/api/auth/login", json={
                "username": uname, "password": "OldPass@123", "remember_me": True
            }).get_json()
            self.assertTrue(st_login["success"])
            self.assertEqual(st_login["expires_in_hours"], 30 * 24)
            tok1 = st_login["token"]
            h1 = {"Authorization": f"Bearer {tok1}"}
            self.assertEqual(self.client.get("/api/auth/me", headers=h1).status_code, 200)

            # 3. logout-all immediately invalidates old token (401)
            r_all = self.client.post("/api/auth/logout-all", headers=h1)
            self.assertEqual(r_all.status_code, 200)
            self.assertEqual(self.client.get("/api/auth/me", headers=h1).status_code, 401)

            # 4. Fresh login works; change-password revokes old token & returns valid rotated token
            tok2 = self.client.post("/api/auth/login", json={
                "username": uname, "password": "OldPass@123", "remember_me": True
            }).get_json()["token"]
            h2 = {"Authorization": f"Bearer {tok2}"}
            chg = self.client.post("/api/auth/change-password", headers=h2, json={
                "current_password": "OldPass@123", "new_password": "NewPass@456"
            }).get_json()
            self.assertTrue(chg["success"])
            self.assertTrue(chg.get("token"))
            # Old token rejected; rotated token accepted
            self.assertEqual(self.client.get("/api/auth/me", headers=h2).status_code, 401)
            self.assertEqual(self.client.get("/api/auth/me", headers={"Authorization": f"Bearer {chg['token']}"}).status_code, 200)
        finally:
            with db.get_connection() as conn:
                cur = conn.cursor()
                cur.execute("DELETE FROM audit_logs WHERE user_id = ?", (uid,))
                cur.execute("DELETE FROM users WHERE id = ?", (uid,))
                conn.commit()

    def test_17_teacher_hr_specific_roles_and_scan_image_size(self):
        """Verify Admin can assign custom Teacher/HR roles and face scan responses return image dimensions."""
        import base64
        import numpy as np
        import cv2
        from unittest.mock import patch
        from backend.models.database import db
        from backend.services.attendance_service import attendance_service

        adm_res = self.client.post("/api/auth/login", json={
            "username": "admin", "password": "Admin@123"
        }).get_json()
        self.assertTrue(adm_res["success"])
        adm_h = {"Authorization": f"Bearer {adm_res['token']}"}
        uname = "test_hr_role_77"
        uid = None
        try:
            # 1. Admin creates a Teacher/HR user with a specific title ("HR Manager")
            res = self.client.post("/api/auth/users", headers=adm_h, json={
                "full_name": "Priya Nair",
                "username": uname,
                "email": "priya.hr@test.local",
                "phone": "+919876543211",
                "password": "HrPass@123",
                "role": "teacher_hr",
                "staff_role": "HR Manager",
            })
            self.assertEqual(res.status_code, 201)
            data = res.get_json()
            self.assertTrue(data["success"])
            self.assertEqual(data["staff_role"], "HR Manager")
            uid = data["user_id"]

            # 2. Directory lists custom staff_role & full_name
            lst = self.client.get("/api/auth/users", headers=adm_h).get_json()
            match = next(u for u in lst["users"] if u["id"] == uid)
            self.assertEqual(match["staff_role"], "HR Manager")
            self.assertEqual(match["full_name"], "Priya Nair")

            # 3. Logging in returns staff_role & full_name
            st_tok = self.client.post("/api/auth/login", json={
                "username": uname, "password": "HrPass@123"
            }).get_json()
            self.assertEqual(st_tok["user"]["staff_role"], "HR Manager")
            self.assertEqual(st_tok["user"]["full_name"], "Priya Nair")

            # 4. Admin updates specific title -> "Head of Department (HOD)"
            upd = self.client.put(f"/api/auth/users/{uid}/role", headers=adm_h, json={
                "role": "teacher_hr",
                "staff_role": "Head of Department (HOD)",
                "full_name": "Dr. Priya Nair",
                "status": "active",
            })
            self.assertEqual(upd.status_code, 200)
            self.assertEqual(upd.get_json()["staff_role"], "Head of Department (HOD)")

            # 5. RBAC: teacher_hr cannot assign roles
            tr_h = {"Authorization": f"Bearer {st_tok['token']}"}
            self.assertEqual(self.client.put(f"/api/auth/users/{uid}/role", headers=tr_h, json={"role": "admin"}).status_code, 403)

            # 6. Face scan unknown_person includes image_size and bounding_box for live name overlay
            blank = np.zeros((120, 160, 3), dtype=np.uint8)
            _, buf = cv2.imencode(".jpg", blank)
            img_b64 = "data:image/jpeg;base64," + base64.b64encode(buf).decode("ascii")
            with patch("backend.services.attendance_service.biometric_service.evaluate_liveness", return_value={"face_detected": True, "is_sharp": True, "blur_score": 120.0}), \
                 patch("backend.services.attendance_service.biometric_service.extract_face_embedding", return_value=(np.zeros(128), (10, 90, 80, 20))), \
                 patch("backend.services.attendance_service.biometric_service.match_face", return_value=(None, 0.0, 0.9)):
                scan_res = attendance_service.process_biometric_scan(img_b64)
                self.assertEqual(scan_res["status"], "unknown_person")
                self.assertEqual(scan_res["image_size"], {"width": 160, "height": 120})
                self.assertEqual(scan_res["bounding_box"], (10, 90, 80, 20))
        finally:
            if uid:
                with db.get_connection() as conn:
                    cur = conn.cursor()
                    cur.execute("DELETE FROM audit_logs WHERE user_id = ? OR entity_id = ?", (uid, str(uid)))
                    cur.execute("DELETE FROM users WHERE id = ?", (uid,))
                    conn.commit()

    def test_18_admin_leave_approval_and_applicant_details(self):
        """Verify Admin leave applicants list, direct Teacher/Student leave approval, rich details, and RBAC."""
        from backend.models.database import db
        from backend.services.auth_service import auth_service

        adm_res = self.client.post("/api/auth/login", json={"username": "admin", "password": "Admin@123"}).get_json()
        adm_h = {"Authorization": f"Bearer {adm_res['token']}"}

        # Teacher account created via Settings (no initial employee_id)
        tr_uname = "test_leave_tr_88"
        tr_uid = auth_service.create_user(
            tr_uname, "tr88@test.local", "TrPass@123", "teacher_hr",
            staff_role="Class Teacher", full_name="Prof. Sameer Rao", phone="+919876543288", actor_username="admin"
        )["user_id"]
        created_leave_ids = []
        created_emp_id = None
        try:
            # 1. Admin applicants endpoint lists both Students and Teachers
            app_res = self.client.get("/api/leaves/applicants", headers=adm_h)
            self.assertEqual(app_res.status_code, 200)
            apps = app_res.get_json()["applicants"]
            tr_match = next(a for a in apps if a.get("user_id") == tr_uid)
            self.assertEqual(tr_match["applicant_type"], "Teacher / HR")
            self.assertEqual(tr_match["role_title"], "Class Teacher")

            # 2. Teacher logs in and submits a leave request (auto-provisions profile)
            tr_tok = self.client.post("/api/auth/login", json={"username": tr_uname, "password": "TrPass@123"}).get_json()["token"]
            tr_h = {"Authorization": f"Bearer {tr_tok}"}
            # Student/teacher cannot access /api/leaves/applicants
            self.assertEqual(self.client.get("/api/leaves/applicants", headers=tr_h).status_code, 403)

            req_res = self.client.post("/api/leaves", headers=tr_h, json={
                "start_date": "2026-12-28",
                "end_date": "2026-12-29",
                "leave_type": "Medical",
                "reason": "Fever rest"
            })
            self.assertEqual(req_res.status_code, 201)
            lid1 = req_res.get_json()["leave_id"]
            created_leave_ids.append(lid1)

            # 3. Teacher cannot approve/reject their own or anyone's leave (Admin only)
            self.assertEqual(self.client.put(f"/api/leaves/{lid1}/review", headers=tr_h, json={"decision": "Approved"}).status_code, 403)

            # 4. Admin lists leaves with rich teacher details and filter by role_type=teacher_hr
            lv_res = self.client.get("/api/leaves?role_type=teacher_hr&search=Sameer", headers=adm_h).get_json()
            lv = next(x for x in lv_res["leaves"] if x["id"] == lid1)
            self.assertEqual(lv["full_name"], "Prof. Sameer Rao")
            self.assertEqual(lv["role_title"], "Class Teacher")
            self.assertEqual(lv["email"], "tr88@test.local")
            self.assertEqual(lv["total_days"], 2)

            # 5. Admin directly approves & grants leave for a specific student (EMP001)
            stu_app = next(a for a in apps if a.get("employee_code") == "EMP001")
            grant_res = self.client.post("/api/leaves", headers=adm_h, json={
                "employee_id": stu_app["employee_id"],
                "start_date": "2026-12-30",
                "end_date": "2026-12-30",
                "leave_type": "Duty",
                "reason": "Hackathon event",
                "auto_approve": True
            })
            self.assertEqual(grant_res.status_code, 201)
            g_data = grant_res.get_json()
            self.assertEqual(g_data["status"], "Approved")
            created_leave_ids.append(g_data["leave_id"])
        finally:
            with db.get_connection() as conn:
                cur = conn.cursor()
                cur.execute("SELECT employee_id FROM users WHERE id = ?", (tr_uid,))
                row = cur.fetchone()
                created_emp_id = row[0] if row else None
                for lid in created_leave_ids:
                    cur.execute("DELETE FROM leaves WHERE id = ?", (lid,))
                cur.execute("DELETE FROM notifications WHERE message LIKE ?", ("%Sameer%",))
                cur.execute("DELETE FROM audit_logs WHERE user_id = ?", (tr_uid,))
                cur.execute("DELETE FROM users WHERE id = ?", (tr_uid,))
                if created_emp_id:
                    cur.execute("DELETE FROM employees WHERE id = ?", (created_emp_id,))
                conn.commit()

    def test_19_student_overall_dashboard_graphs(self):
        """Verify GET /api/reports/my-summary returns Student overall percentage, breakdown, 6-month trend & subject data."""
        from backend.models.database import db
        from backend.services.employee_service import employee_service

        stu_code = "STU_DASH_99"
        adm_res = self.client.post("/api/auth/login", json={"username": "admin", "password": "Admin@123"}).get_json()
        adm_h = {"Authorization": f"Bearer {adm_res['token']}"}

        emp_res = employee_service.create_employee({
            "employee_code": stu_code,
            "full_name": "Graph Test Student",
            "email": "graph99@test.local",
            "password": "Pass@99",
            "role": "student_employee",
        }, actor="admin")
        emp_id = emp_res["employee_id"]

        try:
            # Record one On-Time class ("Math") & one Late class ("Physics")
            r_m1 = self.client.post("/api/attendance/manual-mark", headers=adm_h, json={
                "student_id": stu_code, "status": "Present", "subject": "Math", "date": "20-12-2026"
            })
            self.assertEqual(r_m1.status_code, 200)
            r_m2 = self.client.post("/api/attendance/manual-mark", headers=adm_h, json={
                "student_id": stu_code, "status": "Present", "shift_status": "Late", "subject": "Physics", "date": "21-12-2026"
            })
            self.assertEqual(r_m2.status_code, 200)

            stu_tok = self.client.post("/api/auth/login", json={"username": stu_code, "password": "Pass@99"}).get_json()["token"]
            stu_h = {"Authorization": f"Bearer {stu_tok}"}

            r = self.client.get("/api/reports/my-summary", headers=stu_h)
            self.assertEqual(r.status_code, 200)
            s = r.get_json()["summary"]
            self.assertEqual(s["profile"]["employee_code"], stu_code)
            self.assertGreaterEqual(s["attended_days"], 2)
            self.assertEqual(len(s["breakdown"]["labels"]), 4)
            self.assertEqual(len(s["monthly_trend"]["labels"]), 6)
            self.assertIn("Math", s["subject_breakdown"]["labels"])
            self.assertIn("Physics", s["subject_breakdown"]["labels"])
            self.assertEqual(len(s["recent_records"]), 2)
        finally:
            with db.get_connection() as conn:
                cur = conn.cursor()
                cur.execute("DELETE FROM attendance WHERE student_id = ?", (stu_code,))
                cur.execute("DELETE FROM students WHERE student_id = ?", (stu_code,))
                cur.execute("DELETE FROM users WHERE username = ?", (stu_code,))
                cur.execute("DELETE FROM employees WHERE id = ?", (emp_id,))
                conn.commit()

if __name__ == "__main__":
    unittest.main()

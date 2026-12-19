# Attendance Management Studio 2.2
> **Enterprise Face Biometrics, Multi-Channel OTP Auth & Attendance Monitoring System**

An AI-powered attendance platform featuring deep facial biometrics (128-d ResNet embeddings), anti-spoofing liveness detection (Eye-Aspect-Ratio + Laplacian blur filtering), multi-face group scanning, GPS geofencing, Email & Phone (SMS) OTP authentication, Forgot Password reset, Parent/Guardian absent notifications, Leave & Holiday management, Class Timetable auto-select, Calendar Heatmaps, PDF/Excel/CSV reports, and installable PWA support.

---

## Key Features

- **Biometric AI Recognition**: 128-d ResNet face embeddings, anti-duplicate enrollment, multi-face classroom group scanning (live or uploaded photo), and mobile 1:1 self check-in with optional GPS geofencing.
- **Anti-Spoofing & Liveness**: Dual-stage blink detection (EAR) + texture sharpness validation (Laplacian variance).
- **Email & Phone Authentication + OTP**:
  - Sign in with **Username, Email, Phone Number, or Student/Employee ID**.
  - **2-Step OTP verification** and **3-Step Forgot Password reset** for **Admin**, **Teacher / Faculty**, and **Student / Employee**.
  - Supports **Email OTP (SMTP)** and **Phone SMS OTP (Twilio)** with channel switching and safe **Demo Mode** when gateways aren't configured yet.
- **Parent / Guardian Absent Alerts**: Store guardian name, phone number, and email per student. Automatically notifies parents when a student is marked **Absent** (plus bulk trigger excluding approved leaves and holidays) with full delivery logs.
- **Leaves, Holidays & Notifications**: Leave application/approval workflow, holiday calendar excluded from attendance penalties, and real-time notification bell.
- **Smart Camera Terminal**: Full-screen Kiosk Mode, toggleable voice announcements, and weekly timetable auto-selection of active subject/category.
- **Analytics, PDF Reports & PWA**: Monthly calendar heatmap, zero-dependency searchable PDF exports (`%PDF-1.4`), Excel/CSV downloads, automated email reports, and installable mobile PWA (`manifest.json` + `sw.js`).
- **Role-Based Portals**: Administrator, Faculty/HR, and Student/Employee (`My Profile`, personal calendar/PDF, Change Password, and email/phone editor).

---

## Quick Start (Local)

### Prerequisites
- Python 3.10+
- Webcam (optional for photo upload mode)

### Installation
```bash
pip install -r requirements.txt
```

### Run Server
```bash
python run_server.py
```
Or double-click `run_web_server.bat` on Windows.
Access the web portal at: **http://localhost:5000**

### Default Accounts (Change passwords in production!)
| Role | Username | Password |
|---|---|---|
| **Admin** | `admin` | `Admin@123` |
| **Faculty / HR** | `teacher` | `Teacher@123` |
| **Student** | `EMP001` | `Student@123` |

### Run Automated Tests
```bash
python -m unittest tests/test_system.py -v
```

---

## Cloud Deployment (Render / Docker)

This repository includes `Dockerfile`, `.dockerignore`, `.env.example`, and `render.yaml`:
1. Push your latest `main` branch to GitHub (`https://github.com/afrozbrhman-netizen/facial-system`).
2. In **[Render Dashboard](https://dashboard.render.com)**, connect the repository as a **Web Service** (Docker runtime) or **Blueprint** (`render.yaml`).
3. Health check is configured at **`/api/health`** on port **`10000`** with `ALLOW_DEFAULT_STUDENT_PASSWORD=false`.
4. **Optional pending configuration in Render Environment** (or directly in **Admin UI → Shift Rules & Setup**):
   - **Real Email OTP & Alerts**: `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `OTP_DEMO_MODE=false`
   - **Real Phone SMS OTP & Parent Absent SMS**: `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER`
   - **Persistent Cloud Database (PostgreSQL)**: See `backend/models/postgres_schema.sql`, `requirements-postgres.txt`, and `scripts/migrate_sqlite_to_postgres.py`. *(Note: the active runtime driver in `backend/models/database.py` currently uses SQLite `attendance.db`; switching queries to PostgreSQL is required before setting `DATABASE_URL` in production.)*

See `.env.example` for the full list of supported environment variables.

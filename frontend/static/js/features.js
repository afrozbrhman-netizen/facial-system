/**
 * Extended Enterprise Features Controller:
 * - Notification Bell & Unread Alerts
 * - Leave Management & Holiday Calendar
 * - Weekly Class Timetable Manager
 * - Admin SMTP Config, Test Email & Automated Alert Emails
 * - Monthly Calendar Heatmap (Reports + Personal Profile)
 * - User Profile, Change Password & Mobile Self Check-In (Face + GPS)
 * - PDF Report Downloads
 * - PWA Service Worker Registration & Install Prompt
 */
const Features = {
  deferredInstallPrompt: null,
  selfStream: null,
  notifTimer: null,
  initialized: false,

  init() {
    if (!this.initialized) {
      this.initialized = true;
      this.bindEvents();
      this.initPwa();
    }
    this.setDefaultMonths();
    this.loadNotifications();
    if (this.notifTimer) clearInterval(this.notifTimer);
    this.notifTimer = setInterval(() => {
      if (API.getToken()) this.loadNotifications();
    }, 30000);
  },

  initPwa() {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
    window.addEventListener("beforeinstallprompt", (e) => {
      e.preventDefault();
      this.deferredInstallPrompt = e;
      const btn = document.getElementById("btn-pwa-install");
      if (btn) btn.style.display = "inline-flex";
    });
    const btnInstall = document.getElementById("btn-pwa-install");
    if (btnInstall) {
      btnInstall.addEventListener("click", async () => {
        if (!this.deferredInstallPrompt) return;
        this.deferredInstallPrompt.prompt();
        await this.deferredInstallPrompt.userChoice;
        this.deferredInstallPrompt = null;
        btnInstall.style.display = "none";
      });
    }
  },

  setDefaultMonths() {
    const now = new Date();
    const ym = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
    ["report-cal-month", "profile-cal-month"].forEach((id) => {
      const el = document.getElementById(id);
      if (el && !el.value) el.value = ym;
    });
    const paDate = document.getElementById("parent-alert-date");
    if (paDate && !paDate.value) {
      paDate.value = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
    }
  },

  bindEvents() {
    // Notification bell dropdown toggle
    const bell = document.getElementById("btn-notif-bell");
    const dropdown = document.getElementById("notif-dropdown");
    if (bell && dropdown) {
      bell.addEventListener("click", (e) => {
        e.stopPropagation();
        const open = dropdown.style.display === "block";
        dropdown.style.display = open ? "none" : "block";
        if (!open) this.loadNotifications();
      });
      document.addEventListener("click", (e) => {
        if (!dropdown.contains(e.target) && e.target !== bell) {
          dropdown.style.display = "none";
        }
      });
    }

    const markAllBtn = document.getElementById("btn-notif-read-all");
    if (markAllBtn) {
      markAllBtn.addEventListener("click", async () => {
        await API.request("/api/settings/notifications/read-all", { method: "POST" });
        await this.loadNotifications();
      });
    }

    // Leave application form (Students & Teachers)
    const leaveForm = document.getElementById("leave-apply-form");
    if (leaveForm) {
      leaveForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        await this.applyLeave();
      });
    }

    // Admin direct leave grant / approval form & live student/teacher preview
    const adminGrantForm = document.getElementById("admin-leave-grant-form");
    if (adminGrantForm) {
      adminGrantForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        await this.adminGrantLeave();
      });
    }
    const adminTargetSel = document.getElementById("admin-leave-target");
    if (adminTargetSel) {
      adminTargetSel.addEventListener("change", () => this.renderSelectedApplicantPreview());
    }

    // Holiday add form
    const holidayForm = document.getElementById("holiday-add-form");
    if (holidayForm) {
      holidayForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        await this.addHoliday();
      });
    }

    // Change password form
    const chgPwdForm = document.getElementById("change-password-form");
    if (chgPwdForm) {
      chgPwdForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        await this.changePassword();
      });
    }

    // SMTP config form
    const smtpForm = document.getElementById("settings-smtp-form");
    if (smtpForm) {
      smtpForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        await this.saveSmtpSettings();
      });
    }

    // SMS config form
    const smsForm = document.getElementById("settings-sms-form");
    if (smsForm) {
      smsForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        await this.saveSmsSettings();
      });
    }

    // Update contact (email & phone) form in My Profile
    const contactForm = document.getElementById("update-contact-form");
    if (contactForm) {
      contactForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        await this.updateMyContact();
      });
    }

    // Timetable add form
    const ttForm = document.getElementById("settings-timetable-form");
    if (ttForm) {
      ttForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        await this.addTimetableSlot();
      });
    }
  },

  // ------------------------------------------------------------------
  // NOTIFICATIONS
  // ------------------------------------------------------------------
  async loadNotifications() {
    if (!API.getToken()) return;
    const badge = document.getElementById("notif-unread-badge");
    const list = document.getElementById("notif-list");
    try {
      const res = await API.request("/api/settings/notifications");
      if (!res.success) return;
      const items = res.notifications || [];
      const unread = items.filter((n) => !n.is_read).length;
      if (badge) {
        if (unread > 0) {
          badge.textContent = unread > 9 ? "9+" : String(unread);
          badge.style.display = "flex";
        } else {
          badge.style.display = "none";
        }
      }
      if (list) {
        if (!items.length) {
          list.innerHTML = `<div class="notif-empty">No notifications yet.</div>`;
        } else {
          list.innerHTML = items.map((n) => `
            <div class="notif-item ${n.is_read ? "" : "unread"} notif-${n.type || "info"}">
              <div class="notif-item-title">${this.escapeHtml(n.title)}</div>
              <div class="notif-item-msg">${this.escapeHtml(n.message)}</div>
              <div class="notif-item-time">${this.escapeHtml(n.created_at || "")}</div>
            </div>
          `).join("");
        }
      }
    } catch {}
  },

  // ------------------------------------------------------------------
  // LEAVES & HOLIDAYS
  // ------------------------------------------------------------------
  renderPersonDetailsCard(p, extraHtml = "") {
    if (!p) return "";
    const esc = (v) => this.escapeHtml(v ?? "");
    const initials = (p.full_name || p.employee_code || "U").slice(0, 2).toUpperCase();
    const avatar = p.profile_photo_path
      ? `<img src="/${esc(p.profile_photo_path)}" alt="${esc(p.full_name)}" style="width:46px;height:46px;border-radius:12px;object-fit:cover;border:1.5px solid var(--primary);flex-shrink:0;">`
      : `<div style="width:46px;height:46px;border-radius:12px;background:var(--primary-light);display:flex;align-items:center;justify-content:center;font-weight:800;font-size:15px;color:#a5b4fc;flex-shrink:0;">${esc(initials)}</div>`;
    const typeCls = p.applicant_type === "Teacher / HR" ? "badge-purple" : "badge-success";
    const contact = [p.phone, p.email].filter(Boolean).map(esc).join(" • ") || "No contact on file";
    const parentInfo = p.applicant_type === "Student" && (p.parent_name || p.parent_phone || p.parent_email)
      ? `<div style="font-size:11.5px;color:var(--text-dim);margin-top:4px;">Parent: ${esc(p.parent_name || "Guardian")} ${p.parent_phone ? `(${esc(p.parent_phone)})` : ""}</div>`
      : "";
    return `
      <div style="padding:12px;border-radius:12px;background:rgba(255,255,255,0.035);border:1px solid var(--border);font-size:12.5px;line-height:1.5;">
        <div style="display:flex;gap:12px;align-items:center;margin-bottom:8px;">
          ${avatar}
          <div style="min-width:0;flex:1;">
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              <strong style="font-size:14px;color:#fff;">${esc(p.full_name)}</strong>
              <span class="badge ${typeCls}">${esc(p.role_title || p.applicant_type)}</span>
            </div>
            <div style="font-size:12px;color:var(--accent);">ID: ${esc(p.employee_code)} • ${esc(p.department_name || "General")}</div>
          </div>
        </div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:4px 12px;color:var(--text-muted);">
          <div><strong>Class / Title:</strong> ${esc(p.designation_class || p.role_title || "—")}</div>
          <div><strong>Present Days:</strong> ${Number(p.present_days ?? 0)}</div>
          <div style="grid-column:1/-1;"><strong>Contact:</strong> ${contact}</div>
        </div>
        ${parentInfo}
        ${extraHtml}
      </div>
    `;
  },

  async loadLeaveApplicants() {
    const role = (Auth.currentUser?.role || "").toLowerCase().trim();
    const sel = document.getElementById("admin-leave-target");
    if (role !== "admin" || !sel) return;
    try {
      const res = await API.request("/api/leaves/applicants");
      const list = res.applicants || [];
      this._leaveApplicants = list;
      const students = list.filter((x) => x.applicant_type !== "Teacher / HR");
      const teachers = list.filter((x) => x.applicant_type === "Teacher / HR");
      const optHtml = (p) => {
        const key = p.employee_id ? `emp:${p.employee_id}` : `usr:${p.user_id}`;
        const label = `${p.full_name} (${p.employee_code}) — ${p.role_title || p.applicant_type}`;
        return `<option value="${this.escapeHtml(key)}">${this.escapeHtml(label)}</option>`;
      };
      sel.innerHTML = `<option value="">-- Choose a Student or Teacher --</option>`
        + (students.length ? `<optgroup label="Students">${students.map(optHtml).join("")}</optgroup>` : "")
        + (teachers.length ? `<optgroup label="Teachers &amp; HR">${teachers.map(optHtml).join("")}</optgroup>` : "");
      this.renderSelectedApplicantPreview();
    } catch {}
  },

  renderSelectedApplicantPreview() {
    const sel = document.getElementById("admin-leave-target");
    const box = document.getElementById("admin-leave-applicant-card");
    if (!sel || !box) return;
    const val = sel.value;
    if (!val || !this._leaveApplicants) {
      box.style.display = "none";
      box.innerHTML = "";
      return;
    }
    const person = this._leaveApplicants.find((p) => {
      const key = p.employee_id ? `emp:${p.employee_id}` : `usr:${p.user_id}`;
      return key === val;
    });
    if (!person) {
      box.style.display = "none";
      return;
    }
    box.innerHTML = this.renderPersonDetailsCard(person);
    box.style.display = "block";
  },

  async adminGrantLeave() {
    const targetVal = document.getElementById("admin-leave-target")?.value || "";
    if (!targetVal) {
      API.showToast("Select a specific student or teacher first.", "warning");
      return;
    }
    const [kind, idStr] = targetVal.split(":");
    const payload = {
      start_date: document.getElementById("admin-leave-start").value,
      end_date: document.getElementById("admin-leave-end").value,
      leave_type: document.getElementById("admin-leave-type").value,
      reason: document.getElementById("admin-leave-reason").value.trim(),
      auto_approve: true,
    };
    if (kind === "emp") payload.employee_id = parseInt(idStr, 10);
    else payload.user_id = parseInt(idStr, 10);

    try {
      const res = await API.request("/api/leaves", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      if (res.success) {
        API.showToast(res.message, "success");
        document.getElementById("admin-leave-grant-form").reset();
        this.renderSelectedApplicantPreview();
        await this.loadLeaves();
        await this.loadLeaveApplicants();
      } else {
        API.showToast(res.message || "Could not approve leave.", "error");
      }
    } catch (err) {
      API.showToast(err.message || "Failed to approve leave.", "error");
    }
  },

  async loadLeaves() {
    const tbody = document.getElementById("leaves-tbody");
    if (!tbody) return;
    const status = document.getElementById("leave-status-filter")?.value || "";
    const roleType = document.getElementById("leave-role-filter")?.value || "";
    const search = document.getElementById("leave-search-input")?.value.trim() || "";
    const role = (Auth.currentUser?.role || "").toLowerCase().trim();
    const isAdmin = role === "admin";

    const qs = new URLSearchParams();
    if (status) qs.append("status", status);
    if (isAdmin && roleType) qs.append("role_type", roleType);
    if (isAdmin && search) qs.append("search", search);

    try {
      const res = await API.request(`/api/leaves${qs.toString() ? `?${qs.toString()}` : ""}`);
      const leaves = res.leaves || [];
      this._leavesById = {};
      leaves.forEach((l) => { this._leavesById[l.id] = l; });

      if (!leaves.length) {
        tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--text-dim); padding: 20px;">No leave requests found.</td></tr>`;
        return;
      }
      tbody.innerHTML = leaves.map((l) => {
        const badgeCls = l.status === "Approved" ? "badge-success" : l.status === "Rejected" ? "badge-danger" : "badge-warning";
        const typeCls = l.applicant_type === "Teacher / HR" ? "badge-purple" : "badge-info";
        const contactLine = [l.phone, l.email].filter(Boolean).map((x) => this.escapeHtml(x)).join(" • ");
        const deptLine = [l.department_name, l.designation_class].filter(Boolean).map((x) => this.escapeHtml(x)).join(" • ");
        let actions = "";
        if (isAdmin && l.status === "Pending") {
          actions += `<button class="btn btn-primary btn-sm" onclick="Features.openReviewModal(${l.id})">Review &amp; Approve</button> `;
        } else if (isAdmin) {
          actions += `<button class="btn btn-secondary btn-sm" onclick="Features.openReviewModal(${l.id})">Details</button> `;
        }
        if (isAdmin || l.status === "Pending") {
          actions += `<button class="btn btn-secondary btn-sm" style="color:var(--danger);" onclick="Features.deleteLeave(${l.id})">Remove</button>`;
        }
        return `
          <tr>
            <td>
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                <strong>${this.escapeHtml(l.full_name)}</strong>
                <span class="badge ${typeCls || "badge-purple"}" style="font-size:10px;">${this.escapeHtml(l.role_title || l.applicant_type || "Student")}</span>
              </div>
              <div style="font-size:11.5px;color:var(--accent);">${this.escapeHtml(l.employee_code)}${deptLine ? ` • ${deptLine}` : ""}</div>
              ${contactLine ? `<div style="font-size:11px;color:var(--text-dim);">${contactLine}</div>` : ""}
            </td>
            <td style="white-space:nowrap;">${this.escapeHtml(l.start_date)} → ${this.escapeHtml(l.end_date)}<br><span style="font-size:11px;color:var(--text-dim);">${l.total_days || 1} day(s)</span></td>
            <td>${this.escapeHtml(l.leave_type)}</td>
            <td>${this.escapeHtml(l.reason || "—")}</td>
            <td>
              <span class="badge ${badgeCls}">${this.escapeHtml(l.status)}</span>
              ${l.approved_by ? `<div style="font-size:10.5px;color:var(--text-dim);margin-top:3px;">by ${this.escapeHtml(l.approved_by)}</div>` : ""}
            </td>
            <td style="white-space: nowrap;">${actions || "—"}</td>
          </tr>
        `;
      }).join("");
    } catch {
      tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--danger); padding: 20px;">Failed to load leave requests.</td></tr>`;
    }
  },

  openReviewModal(leaveId) {
    const l = this._leavesById?.[leaveId];
    const modal = document.getElementById("modal-review-leave");
    const body = document.getElementById("review-leave-body");
    const footer = document.getElementById("review-leave-footer");
    if (!l || !modal || !body || !footer) return;

    const esc = (v) => this.escapeHtml(v ?? "");
    const statusCls = l.status === "Approved" ? "badge-success" : l.status === "Rejected" ? "badge-danger" : "badge-warning";
    const leaveDetailHtml = `
      <div style="margin-top:10px;padding-top:10px;border-top:1px solid var(--border);display:grid;grid-template-columns:1fr 1fr;gap:6px 12px;">
        <div><strong>Dates:</strong> ${esc(l.start_date)} → ${esc(l.end_date)}</div>
        <div><strong>Duration:</strong> ${l.total_days || 1} day(s)</div>
        <div><strong>Leave Type:</strong> ${esc(l.leave_type)}</div>
        <div><strong>Status:</strong> <span class="badge ${statusCls}">${esc(l.status)}</span></div>
        <div style="grid-column:1/-1;"><strong>Reason:</strong> ${esc(l.reason || "—")}</div>
      </div>
    `;
    body.innerHTML = this.renderPersonDetailsCard(l, leaveDetailHtml);

    if (l.status === "Pending") {
      footer.innerHTML = `
        <button type="button" class="btn btn-secondary" onclick="Features.closeReviewModal()">Cancel</button>
        <button type="button" class="btn btn-danger" onclick="Features.submitModalDecision(${l.id}, 'Rejected')">Reject</button>
        <button type="button" class="btn btn-success" onclick="Features.submitModalDecision(${l.id}, 'Approved')">Approve Leave</button>
      `;
    } else {
      footer.innerHTML = `<button type="button" class="btn btn-secondary" onclick="Features.closeReviewModal()">Close</button>`;
    }
    modal.classList.add("active");
  },

  closeReviewModal() {
    const modal = document.getElementById("modal-review-leave");
    if (modal) modal.classList.remove("active");
  },

  async submitModalDecision(leaveId, decision) {
    await this.reviewLeave(leaveId, decision);
    this.closeReviewModal();
  },

  async applyLeave() {
    const start_date = document.getElementById("leave-start").value;
    const end_date = document.getElementById("leave-end").value;
    const leave_type = document.getElementById("leave-type").value;
    const reason = document.getElementById("leave-reason").value.trim();

    try {
      const res = await API.request("/api/leaves", {
        method: "POST",
        body: JSON.stringify({ start_date, end_date, leave_type, reason })
      });
      if (res.success) {
        API.showToast(res.message, "success");
        document.getElementById("leave-apply-form").reset();
        await this.loadLeaves();
        this.loadNotifications();
      } else {
        API.showToast(res.message || "Could not submit leave request.", "error");
      }
    } catch (err) {
      API.showToast(err.message || "Failed to submit leave request.", "error");
    }
  },

  async reviewLeave(id, decision) {
    try {
      const res = await API.request(`/api/leaves/${id}/review`, {
        method: "PUT",
        body: JSON.stringify({ decision })
      });
      API.showToast(res.message || "Updated", res.success ? "success" : "error");
      await this.loadLeaves();
      this.loadNotifications();
    } catch {
      API.showToast("Failed to update leave request.", "error");
    }
  },

  async deleteLeave(id) {
    if (!confirm("Remove this leave request?")) return;
    try {
      const res = await API.request(`/api/leaves/${id}`, { method: "DELETE" });
      API.showToast(res.message || "Removed", res.success ? "success" : "error");
      await this.loadLeaves();
    } catch {}
  },

  async loadHolidays() {
    const el = document.getElementById("holidays-list");
    if (!el) return;
    const isAdmin = (Auth.currentUser?.role || "").toLowerCase() === "admin";
    try {
      const res = await API.request("/api/holidays");
      const items = res.holidays || [];
      if (!items.length) {
        el.innerHTML = `<div style="color: var(--text-dim); padding: 12px; font-size: 13px;">No holidays configured yet.</div>`;
        return;
      }
      el.innerHTML = items.map((h) => `
        <div class="list-row-item">
          <div>
            <strong>${this.escapeHtml(h.name)}</strong>
            <span style="font-size: 12px; color: var(--accent); margin-left: 8px;">${this.escapeHtml(h.holiday_date)}</span>
          </div>
          ${isAdmin ? `<button class="btn btn-secondary btn-sm" style="color: var(--danger);" onclick="Features.deleteHoliday(${h.id})">Delete</button>` : ""}
        </div>
      `).join("");
    } catch {}
  },

  async addHoliday() {
    const holiday_date = document.getElementById("holiday-date").value;
    const name = document.getElementById("holiday-name").value.trim();
    try {
      const res = await API.request("/api/holidays", {
        method: "POST",
        body: JSON.stringify({ holiday_date, name })
      });
      if (res.success) {
        API.showToast(res.message, "success");
        document.getElementById("holiday-add-form").reset();
        await this.loadHolidays();
        this.loadNotifications();
      } else {
        API.showToast(res.message || "Could not add holiday.", "error");
      }
    } catch {
      API.showToast("Failed to add holiday.", "error");
    }
  },

  async deleteHoliday(id) {
    if (!confirm("Delete this holiday?")) return;
    const res = await API.request(`/api/holidays/${id}`, { method: "DELETE" });
    API.showToast(res.message || "Deleted", res.success ? "success" : "error");
    await this.loadHolidays();
  },

  // ------------------------------------------------------------------
  // TIMETABLE MANAGER
  // ------------------------------------------------------------------
  async loadTimetable() {
    const el = document.getElementById("settings-timetable-list");
    if (!el) return;
    try {
      const res = await API.request("/api/timetable");
      const items = res.timetable || [];
      if (!items.length) {
        el.innerHTML = `<div style="color: var(--text-dim); padding: 10px; font-size: 13px;">No timetable slots configured yet. Add weekly slots above to auto-select subjects in the Camera Terminal.</div>`;
        return;
      }
      el.innerHTML = items.map((t) => `
        <div class="list-row-item">
          <div>
            <span class="badge badge-purple" style="margin-right: 8px;">${this.escapeHtml(t.day_name)}</span>
            <strong>${this.escapeHtml(t.subject)}</strong>
            <span style="font-size: 12px; color: var(--text-muted); margin-left: 8px;">${this.escapeHtml(t.start_time)}–${this.escapeHtml(t.end_time)} • ${this.escapeHtml(t.category)}${t.room ? ` • ${this.escapeHtml(t.room)}` : ""}</span>
          </div>
          <button class="btn btn-secondary btn-sm" style="color: var(--danger);" onclick="Features.deleteTimetableSlot(${t.id})">Delete</button>
        </div>
      `).join("");
    } catch {}
  },

  async addTimetableSlot() {
    const payload = {
      day_of_week: parseInt(document.getElementById("tt-day").value, 10),
      start_time: document.getElementById("tt-start").value,
      end_time: document.getElementById("tt-end").value,
      subject: document.getElementById("tt-subject").value.trim(),
      category: document.getElementById("tt-category").value,
      room: document.getElementById("tt-room").value.trim()
    };
    const res = await API.request("/api/timetable", { method: "POST", body: JSON.stringify(payload) });
    if (res.success) {
      API.showToast(res.message, "success");
      document.getElementById("tt-subject").value = "";
      document.getElementById("tt-room").value = "";
      await this.loadTimetable();
    } else {
      API.showToast(res.message || "Could not add timetable slot.", "error");
    }
  },

  async deleteTimetableSlot(id) {
    const res = await API.request(`/api/timetable/${id}`, { method: "DELETE" });
    API.showToast(res.message || "Removed", res.success ? "success" : "error");
    await this.loadTimetable();
  },

  // ------------------------------------------------------------------
  // SMTP SETTINGS, SECURITY STATUS & GEOFENCING
  // ------------------------------------------------------------------
  async loadSmtpSettings() {
    try {
      const res = await API.request("/api/settings/smtp");
      if (!res.success || !res.smtp) return;
      const s = res.smtp;
      document.getElementById("smtp-enabled").checked = Boolean(s.enabled);
      document.getElementById("smtp-host").value = s.smtp_host || "";
      document.getElementById("smtp-port").value = s.smtp_port || 587;
      document.getElementById("smtp-user").value = s.smtp_user || "";
      document.getElementById("smtp-from").value = s.smtp_from || "";
      document.getElementById("smtp-use-tls").checked = s.use_tls !== false;
      document.getElementById("smtp-password").value = "";

      const badge = document.getElementById("smtp-status-badge");
      if (badge) {
        badge.textContent = s.configured ? `Active (${s.source})` : "Demo Mode (Not Set)";
        badge.className = `badge ${s.configured ? "badge-success" : "badge-warning"}`;
      }
    } catch {}
  },

  async saveSmtpSettings() {
    const payload = {
      enabled: document.getElementById("smtp-enabled").checked,
      smtp_host: document.getElementById("smtp-host").value.trim(),
      smtp_port: parseInt(document.getElementById("smtp-port").value, 10) || 587,
      smtp_user: document.getElementById("smtp-user").value.trim(),
      smtp_password: document.getElementById("smtp-password").value,
      smtp_from: document.getElementById("smtp-from").value.trim(),
      use_tls: document.getElementById("smtp-use-tls").checked
    };
    const res = await API.request("/api/settings/smtp", { method: "PUT", body: JSON.stringify(payload) });
    API.showToast(res.message || "Saved", res.success ? "success" : "error");
    if (res.success) {
      await this.loadSmtpSettings();
      await this.loadSecurityStatus();
    }
  },

  async testSmtpEmail() {
    const to_email = document.getElementById("smtp-test-email").value.trim();
    if (!to_email) {
      API.showToast("Enter a recipient email address first.", "warning");
      return;
    }
    const res = await API.request("/api/settings/smtp/test", {
      method: "POST",
      body: JSON.stringify({ to_email })
    });
    API.showToast(res.message || "Done", res.success ? "success" : "error");
  },

  async loadSmsSettings() {
    try {
      const res = await API.request("/api/settings/sms");
      if (!res.success || !res.sms) return;
      const s = res.sms;
      const en = document.getElementById("sms-enabled");
      const sid = document.getElementById("sms-account-sid");
      const from = document.getElementById("sms-from-number");
      const tok = document.getElementById("sms-auth-token");
      if (en) en.checked = Boolean(s.enabled);
      if (sid) sid.value = s.account_sid || "";
      if (from) from.value = s.from_number || "";
      if (tok) tok.value = "";
      const badge = document.getElementById("sms-status-badge");
      if (badge) {
        badge.textContent = s.configured ? `Active (${s.source})` : "Demo Mode (Not Set)";
        badge.className = `badge ${s.configured ? "badge-success" : "badge-warning"}`;
      }
    } catch {}
  },

  async saveSmsSettings() {
    const payload = {
      enabled: document.getElementById("sms-enabled").checked,
      account_sid: document.getElementById("sms-account-sid").value.trim(),
      auth_token: document.getElementById("sms-auth-token").value,
      from_number: document.getElementById("sms-from-number").value.trim()
    };
    const res = await API.request("/api/settings/sms", { method: "PUT", body: JSON.stringify(payload) });
    API.showToast(res.message || "Saved", res.success ? "success" : "error");
    if (res.success) {
      await this.loadSmsSettings();
      await this.loadSecurityStatus();
    }
  },

  async testSms() {
    const to_phone = document.getElementById("sms-test-phone").value.trim();
    if (!to_phone) {
      API.showToast("Enter a recipient phone number first.", "warning");
      return;
    }
    const res = await API.request("/api/settings/sms/test", {
      method: "POST",
      body: JSON.stringify({ to_phone })
    });
    API.showToast(res.message || "Done", res.success ? "success" : "error");
  },

  async loadSecurityStatus() {
    const panel = document.getElementById("security-status-panel");
    if (!panel) return;
    try {
      const res = await API.request("/api/settings/security-status");
      if (!res.success) return;
      const s = res.security;
      panel.innerHTML = `
        <div class="list-row-item"><span>Database Backend</span><span class="badge ${s.database_backend === "postgresql" ? "badge-success" : "badge-warning"}">${s.database_backend.toUpperCase()}</span></div>
        <div class="list-row-item"><span>SMTP Email Delivery</span><span class="badge ${s.smtp_configured ? "badge-success" : "badge-warning"}">${s.smtp_configured ? `Active (${s.smtp_source})` : "Not Configured"}</span></div>
        <div class="list-row-item"><span>SMS OTP Gateway (Twilio)</span><span class="badge ${s.sms_configured ? "badge-success" : "badge-warning"}">${s.sms_configured ? `Active (${s.sms_source})` : "Not Configured"}</span></div>
        <div class="list-row-item"><span>OTP Demo Mode</span><span class="badge ${s.otp_demo_mode ? "badge-warning" : "badge-success"}">${s.otp_demo_mode ? "ON (Local Testing)" : "OFF (Live Only)"}</span></div>
        <div class="list-row-item"><span>Default Student Password Fallback</span><span class="badge ${s.allow_default_student_password ? "badge-warning" : "badge-success"}">${s.allow_default_student_password ? "Enabled (Local)" : "Hardened (Disabled)"}</span></div>
        <p style="font-size: 12px; color: var(--text-dim); margin-top: 12px;">
          For cloud production, set <code>ALLOW_DEFAULT_STUDENT_PASSWORD=false</code> and attach PostgreSQL via <code>DATABASE_URL</code> (schema &amp; migrator in <code>backend/models/postgres_schema.sql</code> and <code>scripts/migrate_sqlite_to_postgres.py</code>).
        </p>
      `;
    } catch {}
  },

  fillCurrentLocation() {
    if (!navigator.geolocation) {
      API.showToast("Geolocation is not supported in this browser.", "error");
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        document.getElementById("rule-geo-lat").value = pos.coords.latitude.toFixed(6);
        document.getElementById("rule-geo-lng").value = pos.coords.longitude.toFixed(6);
        API.showToast("Campus coordinates captured from your device!", "success");
      },
      () => API.showToast("Location permission denied.", "error"),
      { enableHighAccuracy: true, timeout: 10000 }
    );
  },

  // ------------------------------------------------------------------
  // REPORTS: PDF, ALERTS, EMAIL REPORT & CALENDAR HEATMAP
  // ------------------------------------------------------------------
  async downloadPdf(type = "daily") {
    const token = API.getToken();
    try {
      const resp = await fetch(`/api/reports/export?format=pdf&type=${encodeURIComponent(type)}`, {
        headers: { "Authorization": `Bearer ${token}` }
      });
      if (!resp.ok) throw new Error("Export failed");
      const blob = await resp.blob();
      this.triggerBlobDownload(blob, `attendance_${type}_${new Date().toISOString().slice(0, 10)}.pdf`);
      API.showToast("PDF report downloaded!", "success");
    } catch {
      API.showToast("Failed to download PDF report.", "error");
    }
  },

  async downloadMyPdf() {
    const token = API.getToken();
    const month = document.getElementById("profile-cal-month")?.value || "";
    try {
      const resp = await fetch(`/api/reports/my-pdf${month ? `?month=${encodeURIComponent(month)}` : ""}`, {
        headers: { "Authorization": `Bearer ${token}` }
      });
      if (!resp.ok) throw new Error("Export failed");
      const blob = await resp.blob();
      this.triggerBlobDownload(blob, `my_attendance_${month || "summary"}.pdf`);
      API.showToast("Personal PDF downloaded!", "success");
    } catch {
      API.showToast("Failed to download personal PDF.", "error");
    }
  },

  async sendLowAttendanceAlerts() {
    try {
      const res = await API.request("/api/reports/send-low-attendance-alerts", {
        method: "POST",
        body: JSON.stringify({ threshold: 75 })
      });
      API.showToast(res.message || "Alerts processed.", res.success ? "success" : "error");
      this.loadNotifications();
    } catch {
      API.showToast("Failed to send low-attendance alerts.", "error");
    }
  },

  async sendDailyReportEmail() {
    const recipients = document.getElementById("email-report-recipients").value.trim();
    const format = document.getElementById("email-report-format").value;
    if (!recipients) {
      API.showToast("Enter at least one email address.", "warning");
      return;
    }
    const res = await API.request("/api/reports/send-daily-report", {
      method: "POST",
      body: JSON.stringify({ recipients, type: "daily", format })
    });
    API.showToast(res.message || "Done", res.success ? "success" : "error");
  },

  async loadReportCalendar() {
    const month = document.getElementById("report-cal-month")?.value || "";
    const emp = document.getElementById("report-cal-emp")?.value.trim() || "";
    await this.renderCalendar("report-cal-container", month, emp);
  },

  async loadProfileCalendar() {
    const month = document.getElementById("profile-cal-month")?.value || "";
    await this.renderCalendar("profile-cal-container", month, "");
  },

  _getHijriParts(year, monthIndex, day) {
    const dt = new Date(Date.UTC(year, monthIndex, day, 12, 0, 0));
    try {
      const fmt = new Intl.DateTimeFormat("en-u-ca-islamic-umalqura", {
        day: "numeric",
        month: "long",
        year: "numeric",
        timeZone: "UTC",
      });
      const parts = fmt.formatToParts(dt);
      const get = (t) => (parts.find((p) => p.type === t) || {}).value || "";
      return {
        day: get("day"),
        month: get("month").toUpperCase(),
        year: get("year").replace(/\D/g, ""),
      };
    } catch {
      return { day: "", month: "", year: "" };
    }
  },

  async renderCalendar(containerId, month, employeeCode) {
    const container = document.getElementById(containerId);
    if (!container) return;
    const qs = new URLSearchParams();
    if (month) qs.append("month", month);
    if (employeeCode) qs.append("employee_code", employeeCode);
    try {
      const res = await API.request(`/api/reports/calendar?${qs.toString()}`);
      if (!res.success || !res.calendar) return;
      const cal = res.calendar;
      const [yStr, mStr] = (cal.month || "").split("-");
      const year = parseInt(yStr, 10) || new Date().getFullYear();
      const monthNum = parseInt(mStr, 10) || (new Date().getMonth() + 1);
      const monthIndex = monthNum - 1;
      const monthName = new Date(year, monthIndex, 1)
        .toLocaleString("en-US", { month: "long" })
        .toUpperCase();

      // Convert days list into lookup by day number
      const totalDays = new Date(year, monthNum, 0).getDate();
      const dayMap = {};
      (cal.days || []).forEach((d) => { dayMap[d.day] = d; });

      // Compute Sunday=0..Saturday=6 grid transposed into rows (weekdays) x cols (weeks)
      const firstSunOffset = new Date(year, monthIndex, 1).getDay(); // 0=Sun..6=Sat
      const numWeeks = Math.ceil((firstSunOffset + totalDays) / 7);
      const weekdayLabels = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"];

      // Collect Hijri months & years spanning this Gregorian month
      const hijriMonths = [];
      const hijriYears = [];
      for (let d = 1; d <= totalDays; d++) {
        const hp = this._getHijriParts(year, monthIndex, d);
        if (hp.month && !hijriMonths.includes(hp.month)) hijriMonths.push(hp.month);
        if (hp.year && !hijriYears.includes(hp.year)) hijriYears.push(hp.year);
      }
      const hijriMonthHtml = hijriMonths.map((m) => `<div>${this.escapeHtml(m)}</div>`).join("");
      const hijriYearLabel = hijriYears.length ? `${hijriYears.join("/") }H` : "";

      // Track today for subtle highlight
      const now = new Date();
      const todayKey = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;

      // Build transposed rows (SUN..SAT)
      const rowsHtml = weekdayLabels.map((label, wd) => {
        const isSun = wd === 0;
        const isSat = wd === 6;
        let satCount = 0;

        const cellsHtml = Array.from({ length: numWeeks }, (_, w) => {
          const dayNum = w * 7 + wd - firstSunOffset + 1;
          if (dayNum < 1 || dayNum > totalDays) {
            return `<td class="wall-cal-cell wall-cal-empty"></td>`;
          }
          if (isSat) satCount += 1;

          const d = dayMap[dayNum] || { day: dayNum, date: `${year}-${String(monthNum).padStart(2, "0")}-${String(dayNum).padStart(2, "0")}`, status: "future", note: "" };
          const hp = this._getHijriParts(year, monthIndex, dayNum);
          const isHoliday = d.status === "holiday";
          const isToday = d.date === todayKey;

          // Auto-label 2nd & 4th Saturdays like Indian college wall calendars
          let subLabel = "";
          if (d.note) {
            subLabel = d.note;
          } else if (isSat && satCount === 2) {
            subLabel = "2nd SATURDAY";
          } else if (isSat && satCount === 4) {
            subLabel = "4th SATURDAY";
          }

          const statusCls = ["present", "late", "absent", "leave", "holiday"].includes(d.status)
            ? ` wall-status-${d.status}`
            : "";
          const cls = `wall-cal-cell${isSun ? " wall-sun" : ""}${isHoliday ? " wall-holiday" : ""}${isToday ? " wall-today" : ""}${statusCls}`;
          const hijriTip = hp.day ? ` (${hp.day} ${hp.month} ${hp.year}H)` : "";
          const tip = `${d.date}${hijriTip} — ${d.note || d.status}`;
          const statusDot = ["present", "late", "absent", "leave", "holiday"].includes(d.status)
            ? `<span class="wall-dot wall-dot-${d.status}"></span>`
            : "";

          return `
            <td class="${cls}" title="${this.escapeHtml(tip)}">
              <div class="wall-cell-inner">
                ${statusDot}
                <div class="wall-date-line">
                  <span class="wall-day-num">${dayNum}</span>
                  ${hp.day ? `<span class="wall-hijri-num">${this.escapeHtml(hp.day)}</span>` : ""}
                </div>
                ${subLabel ? `<div class="wall-sub-label">${this.escapeHtml(subLabel)}</div>` : ""}
              </div>
            </td>
          `;
        }).join("");

        return `
          <tr class="wall-cal-row${isSun ? " wall-row-sun" : ""}">
            <th class="wall-weekday-cell">${label}</th>
            ${cellsHtml}
          </tr>
        `;
      }).join("");

      const s = cal.summary;
      container.innerHTML = `
        <div class="wall-cal-meta">
          <strong style="font-size:13px;color:var(--text-muted);">${this.escapeHtml(cal.employee_label)}</strong>
          <div class="cal-legend">
            <span class="cal-dot cal-present"></span> Present (${s.present})
            <span class="cal-dot cal-late"></span> Late (${s.late})
            <span class="cal-dot cal-absent"></span> Absent (${s.absent})
            <span class="cal-dot cal-leave"></span> Leave (${s.leave})
            <span class="cal-dot cal-holiday"></span> Holiday (${s.holiday})
          </div>
        </div>
        <div class="wall-cal-wrap">
          <div class="wall-cal">
            <div class="wall-cal-header">
              <div class="wall-year">${year}</div>
              <div class="wall-month-pill">${this.escapeHtml(monthName)}</div>
              <div class="wall-hijri-months">${hijriMonthHtml}</div>
              ${hijriYearLabel ? `<div class="wall-hijri-year">${this.escapeHtml(hijriYearLabel)}</div>` : ""}
            </div>
            <table class="wall-cal-table" aria-label="${this.escapeHtml(monthName)} ${year} Calendar">
              <tbody>${rowsHtml}</tbody>
            </table>
          </div>
        </div>
      `;
    } catch {
      container.innerHTML = `<div style="color:var(--text-dim);padding:12px;">Unable to load calendar.</div>`;
    }
  },

  // ------------------------------------------------------------------
  // PROFILE, CHANGE PASSWORD & MOBILE SELF CHECK-IN (FACE + GPS)
  // ------------------------------------------------------------------
  async loadProfile() {
    const body = document.getElementById("profile-summary-body");
    if (!body) return;
    try {
      const res = await API.request("/api/auth/me");
      if (!res.success || !res.user) return;
      const u = res.user;
      const photoHtml = u.profile_photo_path
        ? `<img src="/${u.profile_photo_path}" alt="${this.escapeHtml(u.full_name || u.username)}" style="width:68px;height:68px;border-radius:14px;object-fit:cover;border:2px solid var(--primary);">`
        : `<div style="width:68px;height:68px;border-radius:14px;background:var(--primary-light);display:flex;align-items:center;justify-content:center;font-weight:800;font-size:22px;color:#a5b4fc;">${this.escapeHtml((u.full_name || u.username || "U").slice(0, 2).toUpperCase())}</div>`;

      let statsHtml = "";
      if (u.employee_id) {
        const sRes = await API.request(`/api/employees/${u.employee_id}/stats`).catch(() => null);
        if (sRes && sRes.success && sRes.stats) {
          const st = sRes.stats;
          statsHtml = `
            <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:14px;">
              <div class="profile-mini-stat"><div class="stat-val">${st.present_days ?? 0}</div><div class="stat-lbl">Present</div></div>
              <div class="profile-mini-stat"><div class="stat-val">${st.late_days ?? 0}</div><div class="stat-lbl">Late</div></div>
              <div class="profile-mini-stat"><div class="stat-val">${st.attendance_percentage ?? 0}%</div><div class="stat-lbl">Rate</div></div>
            </div>
          `;
        }
      }

      body.innerHTML = `
        <div style="display:flex;gap:14px;align-items:center;margin-bottom:14px;">
          ${photoHtml}
          <div>
            <div style="font-size:18px;font-weight:700;color:#fff;">${this.escapeHtml(u.full_name || u.username)}</div>
            <div style="font-size:12.5px;color:var(--accent);">${this.escapeHtml(u.employee_code || u.username)} • ${this.escapeHtml(u.staff_role || u.role)}</div>
            <div style="font-size:12.5px;color:var(--text-muted);">${this.escapeHtml(u.email || "No email on file")} • ${this.escapeHtml(u.phone || "No phone on file")}</div>
          </div>
        </div>
        <div><strong>Department:</strong> ${this.escapeHtml(u.department_name || "General")}</div>
        <div><strong>Designation:</strong> ${this.escapeHtml(u.designation_class || "—")}</div>
        <div><strong>Last Login:</strong> ${this.escapeHtml(u.last_login || "—")}</div>
        ${statsHtml}
      `;
      const emailIn = document.getElementById("contact-email");
      const phoneIn = document.getElementById("contact-phone");
      if (emailIn) emailIn.value = u.email || "";
      if (phoneIn) phoneIn.value = u.phone || "";
    } catch {}
    await this.loadProfileCalendar();
  },

  async updateMyContact() {
    const email = document.getElementById("contact-email").value.trim();
    const phone = document.getElementById("contact-phone").value.trim();
    const res = await API.request("/api/auth/me/contact", {
      method: "PUT",
      body: JSON.stringify({ email, phone })
    });
    API.showToast(res.message || "Updated", res.success ? "success" : "error");
    if (res.success) await this.loadProfile();
  },

  async changePassword() {
    const current_password = document.getElementById("chg-curr-pwd").value;
    const new_password = document.getElementById("chg-new-pwd").value;
    const confirm_password = document.getElementById("chg-conf-pwd").value;
    if (new_password !== confirm_password) {
      API.showToast("New passwords do not match.", "error");
      return;
    }
    const res = await API.request("/api/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ current_password, new_password })
    });
    if (res.success) {
      if (res.token) {
        API.setToken(res.token, API.isRemembered());
      }
      API.showToast(res.message || "Password changed successfully!", "success");
      document.getElementById("change-password-form").reset();
    } else {
      API.showToast(res.message || "Failed to change password.", "error");
    }
  },

  async toggleSelfCheckInCamera() {
    const video = document.getElementById("self-checkin-video");
    const btn = document.getElementById("btn-self-cam-toggle");
    const status = document.getElementById("self-checkin-status");
    if (this.selfStream) {
      this.stopSelfCheckInCamera();
      return;
    }
    try {
      this.selfStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user" }, audio: false });
      video.srcObject = this.selfStream;
      await video.play();
      if (btn) btn.textContent = "Stop Camera";
      if (status) status.textContent = "Camera ready. Click 'Verify Face & Check In'.";
    } catch {
      API.showToast("Camera permission denied.", "error");
    }
  },

  stopSelfCheckInCamera() {
    if (this.selfStream) {
      this.selfStream.getTracks().forEach((t) => t.stop());
      this.selfStream = null;
    }
    const video = document.getElementById("self-checkin-video");
    if (video) video.srcObject = null;
    const btn = document.getElementById("btn-self-cam-toggle");
    if (btn) btn.textContent = "Start Camera";
    const status = document.getElementById("self-checkin-status");
    if (status) status.textContent = "Camera inactive.";
  },

  async submitSelfCheckIn() {
    const video = document.getElementById("self-checkin-video");
    const status = document.getElementById("self-checkin-status");
    if (!video || !video.videoWidth) {
      API.showToast("Start the camera first.", "warning");
      return;
    }
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext("2d").drawImage(video, 0, 0);
    const image = canvas.toDataURL("image/jpeg", 0.85);

    if (status) status.textContent = "Fetching GPS location...";
    let coords = { lat: null, lng: null };
    if (navigator.geolocation) {
      coords = await new Promise((resolve) => {
        navigator.geolocation.getCurrentPosition(
          (pos) => resolve({ lat: pos.coords.latitude, lng: pos.coords.longitude }),
          () => resolve({ lat: null, lng: null }),
          { enableHighAccuracy: true, timeout: 6000 }
        );
      });
    }

    if (status) status.textContent = "Verifying face & geofence...";
    try {
      const res = await API.request("/api/attendance/self-check-in", {
        method: "POST",
        body: JSON.stringify({ image, lat: coords.lat, lng: coords.lng, mode: "auto", subject: "Auto" })
      });
      const matchedName = res.employee?.full_name ? `${res.employee.full_name}: ` : "";
      if (status) status.textContent = `${matchedName}${res.message || (res.success ? "Checked in!" : "Check-in failed.")}`;
      API.showToast(res.message || "Done", res.success ? "success" : "error");
      if (res.success) await this.loadProfileCalendar();
    } catch (err) {
      if (status) status.textContent = err.message || "Check-in error.";
    }
  },

  async loadAbsentPreview() {
    const tbody = document.getElementById("absent-preview-tbody");
    const sumEl = document.getElementById("absent-preview-summary");
    if (!tbody) return;
    const dateVal = document.getElementById("parent-alert-date")?.value || "";
    try {
      const res = await API.request(`/api/parent-alerts/absent${dateVal ? `?date=${encodeURIComponent(dateVal)}` : ""}`);
      if (!res.success) return;
      if (res.is_holiday) {
        if (sumEl) sumEl.textContent = `${res.date_display} is a holiday (${res.holiday_name}).`;
        tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: var(--text-dim); padding: 16px;">Holiday — no absent alerts needed.</td></tr>`;
        return;
      }
      const list = res.absent_students || [];
      if (sumEl) sumEl.textContent = `${list.length} absent student(s) on ${res.date_display} (approved leaves & holidays excluded).`;
      if (!list.length) {
        tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: #34d399; padding: 16px;">All active students are present or on approved leave!</td></tr>`;
        return;
      }
      tbody.innerHTML = list.map((s) => {
        const contact = s.parent_phone || s.parent_email
          ? `${this.escapeHtml(s.parent_phone || "")}${s.parent_phone && s.parent_email ? " • " : ""}${this.escapeHtml(s.parent_email || "")}`
          : `<span style="color:#f87171;">Missing parent contact</span>`;
        const statusBadge = s.already_notified
          ? `<span class="badge badge-success">Notified (${this.escapeHtml(s.last_alert_status)})</span>`
          : (s.parent_phone || s.parent_email ? `<span class="badge badge-warning">Pending</span>` : `<span class="badge badge-danger">No Contact</span>`);
        return `
          <tr>
            <td><strong>${this.escapeHtml(s.full_name)}</strong><br><code style="color:var(--accent);font-size:11px;">${this.escapeHtml(s.employee_code)}</code></td>
            <td>${this.escapeHtml(s.parent_name || "—")}</td>
            <td style="font-size:12.5px;">${contact}</td>
            <td>${statusBadge}</td>
            <td><button class="btn btn-secondary btn-sm" onclick="Features.sendSingleParentAlert(${s.id})">Send Alert</button></td>
          </tr>
        `;
      }).join("");
    } catch {
      tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: var(--danger); padding: 16px;">Failed to load absent students.</td></tr>`;
    }
  },

  async sendBulkParentAlerts() {
    const dateVal = document.getElementById("parent-alert-date")?.value || "";
    if (!confirm(`Send absent notifications to parents of all unnotified absent students${dateVal ? ` for ${dateVal}` : ""}?`)) return;
    const res = await API.request("/api/parent-alerts/send-absent", {
      method: "POST",
      body: JSON.stringify({ date: dateVal || null, force: false })
    });
    API.showToast(res.message || "Done", res.success ? "success" : "error");
    await this.loadAbsentPreview();
    await this.loadParentAlertLogs();
    this.loadNotifications();
  },

  async sendSingleParentAlert(empId) {
    const dateVal = document.getElementById("parent-alert-date")?.value || "";
    const res = await API.request("/api/parent-alerts/send-one", {
      method: "POST",
      body: JSON.stringify({ employee_id: empId, date: dateVal || null, force: true })
    });
    API.showToast(res.details || res.message || "Sent", res.success ? "success" : "error");
    await this.loadAbsentPreview();
    await this.loadParentAlertLogs();
    this.loadNotifications();
  },

  async loadParentAlertLogs() {
    const tbody = document.getElementById("parent-alert-logs-tbody");
    if (!tbody) return;
    try {
      const res = await API.request("/api/parent-alerts/logs?limit=50");
      const logs = res.logs || [];
      if (!logs.length) {
        tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--text-dim); padding: 16px;">No parent alerts logged yet.</td></tr>`;
        return;
      }
      tbody.innerHTML = logs.map((l) => {
        const cls = l.status === "sent" ? "badge-success" : l.status === "demo" ? "badge-warning" : "badge-danger";
        const contact = `${this.escapeHtml(l.parent_phone || "")}${l.parent_phone && l.parent_email ? " • " : ""}${this.escapeHtml(l.parent_email || "")}` || "In-App Only";
        return `
          <tr>
            <td style="font-size:12px;">${this.escapeHtml(l.created_at)}</td>
            <td><strong>${this.escapeHtml(l.student_name)}</strong><br><code style="font-size:11px;color:var(--accent);">${this.escapeHtml(l.student_code)}</code></td>
            <td style="font-size:12px;">${contact}</td>
            <td><span class="badge badge-purple">${this.escapeHtml(l.channel)}</span></td>
            <td><span class="badge ${cls}">${this.escapeHtml(l.status)}</span></td>
            <td style="font-size:12px;color:var(--text-muted);">${this.escapeHtml(l.details || l.message || "—")}</td>
          </tr>
        `;
      }).join("");
    } catch {}
  },

  triggerBlobDownload(blob, filename) {
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  },

  escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }
};

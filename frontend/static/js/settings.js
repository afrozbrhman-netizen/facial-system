/**
 * System Settings, Attendance Rules, Departments, and Audit Logs Manager
 */
const Settings = {
  async init() {
    this.bindEvents();
    await this.loadRules();
    await this.loadDepartments();
    await this.loadUsers();
    await this.loadAuditLogs();
  },

  bindEvents() {
    // Save rules form
    const rulesForm = document.getElementById("settings-rules-form");
    if (rulesForm) {
      rulesForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        await this.saveRules();
      });
    }

    // Add department form
    const deptForm = document.getElementById("settings-dept-form");
    if (deptForm) {
      deptForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        await this.saveDepartment();
      });
    }

    // Add user form
    const userForm = document.getElementById("settings-user-form");
    if (userForm) {
      userForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        await this.createUser();
      });
    }

    // Specific Teacher / HR Role selectors
    const roleSelect = document.getElementById("new-user-role");
    const staffRoleSelect = document.getElementById("new-user-staff-role");
    const customRoleGroup = document.getElementById("new-user-custom-role-group");
    if (roleSelect && staffRoleSelect) {
      roleSelect.addEventListener("change", () => {
        if (roleSelect.value === "admin") {
          staffRoleSelect.value = "Administrator";
        } else if (staffRoleSelect.value === "Administrator") {
          staffRoleSelect.value = "Teacher / Faculty";
        }
        if (customRoleGroup) customRoleGroup.style.display = staffRoleSelect.value === "__custom__" ? "" : "none";
      });
    }
    if (staffRoleSelect && customRoleGroup) {
      staffRoleSelect.addEventListener("change", () => {
        customRoleGroup.style.display = staffRoleSelect.value === "__custom__" ? "" : "none";
      });
    }

    // Edit user role modal form
    const editRoleForm = document.getElementById("edit-user-role-form");
    if (editRoleForm) {
      editRoleForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        await this.submitEditRole();
      });
    }
  },

  async loadRules() {
    try {
      const res = await API.request("/api/settings/rules");
      if (res.success && res.rule) {
        const r = res.rule;
        const startEl = document.getElementById("rule-start-time");
        const lateEl = document.getElementById("rule-late-time");
        const endEl = document.getElementById("rule-end-time");
        const pctEl = document.getElementById("rule-min-pct");

        if (startEl) startEl.value = r.work_start_time || "09:00 AM";
        if (lateEl) lateEl.value = r.late_threshold_time || "09:15 AM";
        if (endEl) endEl.value = r.work_end_time || "05:00 PM";
        if (pctEl) pctEl.value = r.min_attendance_percent || 75;
        const geoEn = document.getElementById("rule-geofence-enabled");
        const geoLat = document.getElementById("rule-geo-lat");
        const geoLng = document.getElementById("rule-geo-lng");
        const geoRad = document.getElementById("rule-geo-radius");
        if (geoEn) geoEn.checked = Boolean(r.geofence_enabled);
        if (geoLat) geoLat.value = r.geofence_lat ?? "";
        if (geoLng) geoLng.value = r.geofence_lng ?? "";
        if (geoRad) geoRad.value = r.geofence_radius_meters || 200;
      }
    } catch (err) {
      console.error("Error loading rules:", err);
    }
  },

  async saveRules() {
    const start = document.getElementById("rule-start-time").value.trim();
    const late = document.getElementById("rule-late-time").value.trim();
    const end = document.getElementById("rule-end-time").value.trim();
    const pct = parseFloat(document.getElementById("rule-min-pct").value);
    const geofence_enabled = document.getElementById("rule-geofence-enabled")?.checked || false;
    const geofence_lat = document.getElementById("rule-geo-lat")?.value || null;
    const geofence_lng = document.getElementById("rule-geo-lng")?.value || null;
    const geofence_radius_meters = parseInt(document.getElementById("rule-geo-radius")?.value, 10) || 200;

    try {
      const res = await API.request("/api/settings/rules", {
        method: "PUT",
        body: JSON.stringify({
          work_start_time: start,
          late_threshold_time: late,
          work_end_time: end,
          min_attendance_percent: pct,
          geofence_enabled,
          geofence_lat,
          geofence_lng,
          geofence_radius_meters
        })
      });

      if (res.success) {
        API.showToast("Attendance policy rules updated successfully!", "success");
      } else {
        API.showToast(res.message, "error");
      }
    } catch {
      API.showToast("Failed to save rules.", "error");
    }
  },

  async loadDepartments() {
    const listEl = document.getElementById("settings-depts-list");
    if (!listEl) return;

    try {
      const res = await API.request("/api/settings/departments");
      if (!res.success || !res.departments.length) {
        listEl.innerHTML = `<div style="color: var(--text-dim); padding: 14px;">No departments added yet.</div>`;
        return;
      }

      listEl.innerHTML = res.departments.map(d => `
        <div style="display: flex; align-items: center; justify-content: space-between; padding: 10px 14px; background: rgba(255,255,255,0.03); border: 1px solid var(--border); border-radius: 6px; margin-bottom: 8px;">
          <div>
            <strong>${d.name}</strong>
            <span style="font-size: 11px; color: var(--accent); margin-left: 8px;">${d.code || ''}</span>
            <span style="font-size: 12px; color: var(--text-dim); margin-left: 12px;">(${d.employee_count} members)</span>
          </div>
          <button class="btn btn-secondary btn-sm" onclick="Settings.deleteDepartment(${d.id})" style="color: var(--danger); padding: 4px 8px;">Delete</button>
        </div>
      `).join("");
    } catch {}
  },

  async saveDepartment() {
    const name = document.getElementById("dept-name-input").value.trim();
    const code = document.getElementById("dept-code-input").value.trim();

    try {
      const res = await API.request("/api/settings/departments", {
        method: "POST",
        body: JSON.stringify({ name, code })
      });

      if (res.success) {
        API.showToast(res.message, "success");
        document.getElementById("settings-dept-form").reset();
        await this.loadDepartments();
        // Also refresh department selectors
        if (typeof Employees !== "undefined") Employees.loadDepartments();
      } else {
        API.showToast(res.message, "error");
      }
    } catch {
      API.showToast("Failed to add department.", "error");
    }
  },

  async deleteDepartment(deptId) {
    if (!confirm("Are you sure you want to remove this department?")) return;
    try {
      const res = await API.request(`/api/settings/departments/${deptId}`, { method: "DELETE" });
      if (res.success) {
        API.showToast(res.message, "success");
        await this.loadDepartments();
      }
    } catch {}
  },

  async createUser() {
    const full_name = document.getElementById("new-user-fullname")?.value.trim() || "";
    const username = document.getElementById("new-user-username").value.trim();
    const email = document.getElementById("new-user-email").value.trim();
    const phone = document.getElementById("new-user-phone")?.value.trim() || "";
    const password = document.getElementById("new-user-password").value;
    const role = document.getElementById("new-user-role").value;
    const staffSel = document.getElementById("new-user-staff-role")?.value || "";
    const customTxt = document.getElementById("new-user-custom-role")?.value.trim() || "";
    const staff_role = staffSel === "__custom__" ? customTxt : staffSel;
    if (staffSel === "__custom__" && !customTxt) {
      API.showToast("Please type a custom role title.", "warning");
      return;
    }

    try {
      const res = await API.request("/api/auth/users", {
        method: "POST",
        body: JSON.stringify({ full_name, username, email, phone, password, role, staff_role })
      });

      if (res.success) {
        API.showToast(res.message, "success");
        document.getElementById("settings-user-form").reset();
        const customGroup = document.getElementById("new-user-custom-role-group");
        if (customGroup) customGroup.style.display = "none";
        await this.loadUsers();
      } else {
        API.showToast(res.message, "error");
      }
    } catch {
      API.showToast("Failed to create user account.", "error");
    }
  },

  async loadUsers() {
    const tbody = document.getElementById("settings-users-tbody");
    if (!tbody) return;
    try {
      const res = await API.request("/api/auth/users?limit=150");
      if (!res.success || !res.users?.length) {
        tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: var(--text-dim); padding: 16px;">No accounts found.</td></tr>`;
        return;
      }
      const esc = (v) => (typeof Features !== "undefined" ? Features.escapeHtml(v) : String(v ?? ""));
      const roleLabels = { admin: "Admin", teacher_hr: "Teacher / HR", student_employee: "Student / Staff" };
      tbody.innerHTML = res.users.map((u) => {
        const contact = [u.email, u.phone].filter(Boolean).map(esc).join(" • ") || "—";
        const sysLabel = roleLabels[u.role] || u.role;
        const specificTitle = u.staff_role || sysLabel;
        const statusCls = u.status === "active" ? "badge-success" : "badge-danger";
        return `
          <tr>
            <td>
              <strong>${esc(u.full_name || u.username)}</strong>
              <div style="font-size:11.5px;color:var(--accent);">@${esc(u.username)}</div>
            </td>
            <td style="font-size:12.5px;color:var(--text-muted);">${contact}</td>
            <td>
              <span class="badge badge-purple">${esc(sysLabel)}</span>
              <div style="font-size:12px;color:#fff;margin-top:4px;font-weight:600;">${esc(specificTitle)}</div>
            </td>
            <td><span class="badge ${statusCls}">${esc(u.status || "active")}</span></td>
            <td>
              <button type="button" class="btn btn-secondary btn-sm"
                onclick="Settings.openEditRoleModal(${u.id}, '${encodeURIComponent(u.username || "")}', '${encodeURIComponent(u.full_name || "")}', '${encodeURIComponent(u.role || "teacher_hr")}', '${encodeURIComponent(specificTitle)}', '${encodeURIComponent(u.status || "active")}')">
                Edit Role
              </button>
            </td>
          </tr>
        `;
      }).join("");
    } catch {
      tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: var(--danger); padding: 16px;">Unable to load accounts.</td></tr>`;
    }
  },

  openEditRoleModal(userId, encUser, encName, encRole, encTitle, encStatus) {
    this.editingUserId = userId;
    const uname = decodeURIComponent(encUser || "");
    const titleEl = document.getElementById("edit-role-modal-title");
    const subEl = document.getElementById("edit-role-subtitle");
    if (titleEl) titleEl.textContent = `Assign Role — @${uname}`;
    if (subEl) subEl.textContent = "Update access level and specific Teacher / HR / Staff role title.";
    document.getElementById("edit-role-fullname").value = decodeURIComponent(encName || "");
    document.getElementById("edit-role-system").value = decodeURIComponent(encRole || "teacher_hr");
    document.getElementById("edit-role-title").value = decodeURIComponent(encTitle || "");
    document.getElementById("edit-role-status").value = decodeURIComponent(encStatus || "active");
    const modal = document.getElementById("modal-edit-user-role");
    if (modal) modal.classList.add("active");
  },

  closeEditRoleModal() {
    this.editingUserId = null;
    const modal = document.getElementById("modal-edit-user-role");
    if (modal) modal.classList.remove("active");
  },

  async submitEditRole() {
    if (!this.editingUserId) return;
    const payload = {
      full_name: document.getElementById("edit-role-fullname").value.trim(),
      role: document.getElementById("edit-role-system").value,
      staff_role: document.getElementById("edit-role-title").value.trim(),
      status: document.getElementById("edit-role-status").value,
    };
    try {
      const res = await API.request(`/api/auth/users/${this.editingUserId}/role`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      if (res.success) {
        API.showToast(res.message, "success");
        this.closeEditRoleModal();
        await this.loadUsers();
      } else {
        API.showToast(res.message || "Failed to update role.", "error");
      }
    } catch {
      API.showToast("Failed to update user role.", "error");
    }
  },

  async loadAuditLogs() {
    const tbody = document.getElementById("audit-logs-tbody");
    if (!tbody) return;

    try {
      const res = await API.request("/api/settings/audit-logs?limit=50");
      if (!res.success || !res.logs.length) {
        tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: var(--text-dim); padding: 25px;">No audit events recorded yet.</td></tr>`;
        return;
      }

      tbody.innerHTML = res.logs.map(log => `
        <tr>
          <td><span style="font-size: 12px; color: var(--text-muted);">${log.timestamp}</span></td>
          <td><strong>${log.username || 'System'}</strong></td>
          <td><span class="badge badge-purple">${log.action}</span></td>
          <td style="font-size: 13px; color: var(--text-muted);">${log.details || '—'}</td>
          <td><code style="font-size: 11px; color: var(--text-dim);">${log.ip_address || 'local'}</code></td>
        </tr>
      `).join("");
    } catch {}
  }
};

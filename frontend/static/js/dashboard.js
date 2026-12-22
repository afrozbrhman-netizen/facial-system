/**
 * Dashboard Analytics and Chart.js Visualizations (Executive + Student Overall Graphs)
 */
const Dashboard = {
  trendChart: null,
  deptChart: null,
  stuOverallChart: null,
  stuMonthlyChart: null,
  stuSubjectChart: null,

  async init() {
    await this.loadSummary();
  },

  async loadSummary() {
    const role = (Auth.currentUser?.role || "").toLowerCase().trim();
    if (role === "student_employee" || role === "student" || role === "employee") {
      await this.loadStudentSummary();
      return;
    }

    try {
      const res = await API.request("/api/reports/summary");
      if (!res.success) return;

      const s = res.summary;

      // Update Metric Badges
      const totalEl = document.getElementById("stat-total-emp");
      const presentEl = document.getElementById("stat-present-today");
      const lateEl = document.getElementById("stat-late-today");
      const lowAttEl = document.getElementById("stat-low-att");
      const rateEl = document.getElementById("stat-att-rate");

      if (totalEl) totalEl.textContent = s.total_employees;
      if (presentEl) presentEl.textContent = s.present_today;
      if (lateEl) lateEl.textContent = s.late_today;
      if (lowAttEl) lowAttEl.textContent = s.low_attendance_count;
      if (rateEl) rateEl.textContent = `${s.attendance_percentage}%`;

      // Render Charts
      this.renderTrendChart(s.trend);
      this.renderDeptChart(s.department_breakdown);

      // Load Today's feed preview
      this.loadTodayPreview();

    } catch (err) {
      console.error("Failed to load dashboard summary:", err);
    }
  },

  async loadStudentSummary() {
    try {
      const res = await API.request("/api/reports/my-summary");
      if (!res.success || !res.summary) return;
      const s = res.summary;
      const p = s.profile || {};

      const welcomeEl = document.getElementById("stu-dash-welcome");
      const metaEl = document.getElementById("stu-dash-meta");
      const standingEl = document.getElementById("stu-dash-standing");
      if (welcomeEl) welcomeEl.textContent = `Overall Attendance — ${p.full_name || "Student"}`;
      if (metaEl) metaEl.textContent = `ID: ${p.employee_code || ""} • ${p.department_name || "General"} • ${p.designation_class || "Student"}`;
      if (standingEl) {
        const good = s.overall_percentage >= s.min_required_percentage || s.total_working_days === 0;
        standingEl.className = `badge ${good ? "badge-success" : "badge-danger"}`;
        standingEl.textContent = s.standing || (good ? "Good Standing" : "Low Attendance");
      }

      const pctEl = document.getElementById("stu-stat-pct");
      const reqEl = document.getElementById("stu-stat-req");
      const attEl = document.getElementById("stu-stat-attended");
      const totEl = document.getElementById("stu-stat-total");
      const otEl = document.getElementById("stu-stat-ontime");
      const abEl = document.getElementById("stu-stat-absent");
      const centerPct = document.getElementById("stu-chart-center-pct");

      if (pctEl) pctEl.textContent = `${s.overall_percentage}%`;
      if (reqEl) reqEl.textContent = `Minimum Required: ${s.min_required_percentage}%`;
      if (attEl) attEl.textContent = s.attended_days;
      if (totEl) totEl.textContent = `Out of ${s.total_working_days} working day(s)`;
      if (otEl) otEl.textContent = `${s.on_time_days} / ${s.late_days}`;
      if (abEl) abEl.textContent = `${s.absent_days} / ${s.leave_days}`;
      if (centerPct) centerPct.textContent = `${s.overall_percentage}%`;

      this.renderStudentOverallChart(s.breakdown);
      this.renderStudentMonthlyChart(s.monthly_trend, s.min_required_percentage);
      this.renderStudentSubjectChart(s.subject_breakdown);
      this.renderStudentRecentTable(s.recent_records || []);
    } catch (err) {
      console.error("Failed to load student overall dashboard:", err);
    }
  },

  renderStudentOverallChart(breakdown) {
    const ctx = document.getElementById("chart-stu-overall");
    if (!ctx || !breakdown) return;
    if (this.stuOverallChart) this.stuOverallChart.destroy();

    const vals = breakdown.values || [0, 0, 0, 0];
    const hasData = vals.some((v) => v > 0);
    this.stuOverallChart = new Chart(ctx, {
      type: "doughnut",
      data: {
        labels: hasData ? breakdown.labels : ["No Attendance Yet"],
        datasets: [{
          data: hasData ? vals : [1],
          backgroundColor: hasData
            ? ["#10b981", "#f59e0b", "#ef4444", "#3b82f6"]
            : ["#334155"],
          borderWidth: 0
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "72%",
        plugins: {
          legend: {
            position: "bottom",
            labels: { color: "#94a3b8", boxWidth: 10, font: { size: 11 } }
          }
        }
      }
    });
  },

  renderStudentMonthlyChart(trend, minPct = 75) {
    const ctx = document.getElementById("chart-stu-monthly");
    if (!ctx || !trend) return;
    if (this.stuMonthlyChart) this.stuMonthlyChart.destroy();

    const thresholdLine = (trend.labels || []).map(() => minPct);
    this.stuMonthlyChart = new Chart(ctx, {
      type: "bar",
      data: {
        labels: trend.labels || [],
        datasets: [
          {
            type: "bar",
            label: "Monthly Attendance %",
            data: trend.percentages || [],
            backgroundColor: "rgba(99, 102, 241, 0.72)",
            borderColor: "#818cf8",
            borderWidth: 1.5,
            borderRadius: 6
          },
          {
            type: "line",
            label: `Target (${minPct}%)`,
            data: thresholdLine,
            borderColor: "#f59e0b",
            borderDash: [5, 5],
            borderWidth: 2,
            pointRadius: 0,
            fill: false
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: {
            position: "top",
            labels: { color: "#94a3b8", boxWidth: 12, font: { size: 11.5 } }
          }
        },
        scales: {
          x: {
            grid: { color: "rgba(255, 255, 255, 0.05)" },
            ticks: { color: "#94a3b8" }
          },
          y: {
            beginAtZero: true,
            max: 100,
            grid: { color: "rgba(255, 255, 255, 0.05)" },
            ticks: { color: "#94a3b8", callback: (v) => `${v}%` }
          }
        }
      }
    });
  },

  renderStudentSubjectChart(subj) {
    const ctx = document.getElementById("chart-stu-subjects");
    if (!ctx || !subj) return;
    if (this.stuSubjectChart) this.stuSubjectChart.destroy();

    const labels = subj.labels && subj.labels.length ? subj.labels : ["No Subjects Yet"];
    const onTime = subj.labels && subj.labels.length ? subj.on_time : [0];
    const late = subj.labels && subj.labels.length ? subj.late : [0];

    this.stuSubjectChart = new Chart(ctx, {
      type: "bar",
      data: {
        labels,
        datasets: [
          {
            label: "On-Time",
            data: onTime,
            backgroundColor: "#10b981",
            borderRadius: 5
          },
          {
            label: "Late",
            data: late,
            backgroundColor: "#f59e0b",
            borderRadius: 5
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: {
            position: "top",
            labels: { color: "#94a3b8", boxWidth: 12, font: { size: 11.5 } }
          }
        },
        scales: {
          x: {
            stacked: true,
            grid: { color: "rgba(255, 255, 255, 0.05)" },
            ticks: { color: "#94a3b8" }
          },
          y: {
            stacked: true,
            beginAtZero: true,
            grid: { color: "rgba(255, 255, 255, 0.05)" },
            ticks: { color: "#94a3b8", stepSize: 1 }
          }
        }
      }
    });
  },

  renderStudentRecentTable(rows) {
    const tbody = document.getElementById("stu-recent-tbody");
    if (!tbody) return;
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="4" style="text-align: center; color: var(--text-dim); padding: 18px;">No attendance history recorded yet.</td></tr>`;
      return;
    }
    const esc = (v) => (typeof Features !== "undefined" ? Features.escapeHtml(v) : String(v ?? ""));
    tbody.innerHTML = rows.map((r) => {
      const badgeCls = r.status === "Absent"
        ? "badge-danger"
        : (r.shift_status === "Late" ? "badge-warning" : "badge-success");
      const label = r.status === "Absent" ? "Absent" : (r.shift_status || r.status || "Present");
      return `
        <tr>
          <td>${esc(r.date)}</td>
          <td>${esc(r.subject || "General")}</td>
          <td>${esc(r.check_in_time || r.time || "—")}</td>
          <td><span class="badge ${badgeCls}">${esc(label)}</span></td>
        </tr>
      `;
    }).join("");
  },

  renderTrendChart(trend) {
    const ctx = document.getElementById("chart-attendance-trend");
    if (!ctx) return;

    if (this.trendChart) {
      this.trendChart.destroy();
    }

    this.trendChart = new Chart(ctx, {
      type: "line",
      data: {
        labels: trend.labels,
        datasets: [
          {
            label: "Present",
            data: trend.present,
            borderColor: "#6366f1",
            backgroundColor: "rgba(99, 102, 241, 0.15)",
            borderWidth: 2.5,
            fill: true,
            tension: 0.35,
            pointBackgroundColor: "#6366f1"
          },
          {
            label: "Late Arrivals",
            data: trend.late,
            borderColor: "#f59e0b",
            backgroundColor: "rgba(245, 158, 11, 0.1)",
            borderWidth: 2,
            borderDash: [5, 5],
            fill: false,
            tension: 0.35,
            pointBackgroundColor: "#f59e0b"
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: {
            position: "top",
            labels: { color: "#94a3b8", boxWidth: 12, font: { size: 12 } }
          }
        },
        scales: {
          x: {
            grid: { color: "rgba(255, 255, 255, 0.05)" },
            ticks: { color: "#64748b" }
          },
          y: {
            beginAtZero: true,
            grid: { color: "rgba(255, 255, 255, 0.05)" },
            ticks: { color: "#64748b", stepSize: 1 }
          }
        }
      }
    });
  },

  renderDeptChart(depts) {
    const ctx = document.getElementById("chart-dept-breakdown");
    if (!ctx) return;

    if (this.deptChart) {
      this.deptChart.destroy();
    }

    const labels = depts.map(d => d.dept_name);
    const counts = depts.map(d => d.att_count);
    const colors = ["#6366f1", "#06b6d4", "#10b981", "#f59e0b", "#ec4899", "#8b5cf6"];

    this.deptChart = new Chart(ctx, {
      type: "doughnut",
      data: {
        labels: labels.length > 0 ? labels : ["No Attendance"],
        datasets: [{
          data: counts.length > 0 ? counts : [1],
          backgroundColor: labels.length > 0 ? colors.slice(0, labels.length) : ["#334155"],
          borderWidth: 0
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: {
            position: "bottom",
            labels: { color: "#94a3b8", boxWidth: 10, font: { size: 11 } }
          }
        },
        cutout: "70%"
      }
    });
  },

  async loadTodayPreview() {
    const tbody = document.getElementById("today-preview-tbody");
    if (!tbody) return;

    try {
      const res = await API.request("/api/attendance/today");
      if (!res.success || !res.records.length) {
        tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: var(--text-dim); padding: 20px;">No attendance records captured today yet.</td></tr>`;
        return;
      }

      tbody.innerHTML = res.records.slice(0, 5).map(r => `
        <tr>
          <td><strong>${r.name}</strong></td>
          <td>${r.student_id}</td>
          <td>${r.check_in_time || r.time}</td>
          <td>${r.check_out_time || '—'}</td>
          <td>
            <span class="badge ${r.shift_status === 'Late' ? 'badge-warning' : 'badge-success'}">${r.shift_status || 'On-Time'}</span>
          </td>
        </tr>
      `).join("");
    } catch {}
  }
};

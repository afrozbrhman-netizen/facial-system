/**
 * Real-Time Camera Attendance Scanner with Anti-Spoofing & Liveness Display
 */
const Scanner = {
  videoStream: null,
  isScanning: false,
  scanInterval: null,
  scanCooldown: false,
  currentFacingMode: "user", // "user" (front) or "environment" (rear)

  init() {
    this.bindEvents();
  },

  bindEvents() {
    const btnToggle = document.getElementById("btn-toggle-camera");
    if (btnToggle) {
      btnToggle.addEventListener("click", () => {
        if (this.isScanning) {
          this.stopCamera();
        } else {
          this.startCamera();
        }
      });
    }

    const btnFlip = document.getElementById("btn-flip-camera");
    if (btnFlip) {
      btnFlip.addEventListener("click", () => {
        this.flipCamera();
      });
    }

    const btnSnap = document.getElementById("btn-manual-scan");
    if (btnSnap) {
      btnSnap.addEventListener("click", () => {
        this.performScan();
      });
    }

    const btnGroupScan = document.getElementById("btn-group-scan");
    if (btnGroupScan) {
      btnGroupScan.addEventListener("click", () => {
        const frame = this.captureFrame();
        if (!frame) {
          API.showToast("Start the camera first or upload a group photo.", "warning");
          return;
        }
        this.performGroupScan(frame, true);
      });
    }

    const groupPhotoInput = document.getElementById("group-photo-input");
    if (groupPhotoInput) {
      groupPhotoInput.addEventListener("change", (e) => {
        const file = e.target.files?.[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = () => this.performGroupScan(reader.result, false);
        reader.readAsDataURL(file);
        e.target.value = "";
      });
    }

    const btnKiosk = document.getElementById("btn-kiosk-mode");
    if (btnKiosk) {
      btnKiosk.addEventListener("click", () => this.toggleKioskMode());
    }

    const btnAutoTT = document.getElementById("btn-auto-timetable");
    if (btnAutoTT) {
      btnAutoTT.addEventListener("click", () => this.loadCurrentTimetableClass(true));
    }

    document.addEventListener("fullscreenchange", () => {
      if (!document.fullscreenElement) {
        document.body.classList.remove("kiosk-active");
        const kBtn = document.getElementById("btn-kiosk-mode");
        if (kBtn) kBtn.textContent = "Full-Screen Kiosk";
      }
    });
  },

  toggleKioskMode() {
    const active = document.body.classList.toggle("kiosk-active");
    const btn = document.getElementById("btn-kiosk-mode");
    if (btn) btn.textContent = active ? "Exit Kiosk Mode" : "Full-Screen Kiosk";
    try {
      if (active && document.documentElement.requestFullscreen) {
        document.documentElement.requestFullscreen().catch(() => {});
      } else if (!active && document.fullscreenElement && document.exitFullscreen) {
        document.exitFullscreen().catch(() => {});
      }
    } catch {}
  },

  speak(text) {
    const toggle = document.getElementById("toggle-voice-feedback");
    if (toggle && !toggle.checked) return;
    try {
      if ("speechSynthesis" in window) {
        window.speechSynthesis.cancel();
        const u = new SpeechSynthesisUtterance(text);
        u.rate = 1.05;
        window.speechSynthesis.speak(u);
      }
    } catch {}
  },

  async loadCurrentTimetableClass(notify = false) {
    const banner = document.getElementById("timetable-active-banner");
    try {
      const res = await API.request("/api/timetable/current");
      const slot = res.current_class;
      if (slot) {
        const subj = document.getElementById("scanner-subject");
        const cat = document.getElementById("scanner-category");
        if (subj) subj.value = slot.subject;
        if (cat && slot.category) cat.value = slot.category;
        if (banner) {
          banner.style.display = "block";
          banner.textContent = `Auto-selected from timetable: ${slot.subject} (${slot.start_time}–${slot.end_time}${slot.room ? `, ${slot.room}` : ""})`;
        }
        if (notify) API.showToast(`Loaded scheduled class: ${slot.subject}`, "success");
      } else {
        if (banner) banner.style.display = "none";
        if (notify) API.showToast("No class scheduled right now in the timetable.", "info");
      }
    } catch {}
  },

  async performGroupScan(imageB64, fromCamera = true) {
    const mode = document.getElementById("scanner-mode")?.value || "check_in";
    const subject = document.getElementById("scanner-subject")?.value || "Auto";
    const category = document.getElementById("scanner-category")?.value || "Classroom Lecture";
    const resultsEl = document.getElementById("group-scan-results");
    const statusText = document.getElementById("scanner-status-text");

    if (statusText) statusText.textContent = "Running Multi-Face Group Scan...";
    try {
      const res = await API.request("/api/attendance/scan-group", {
        method: "POST",
        body: JSON.stringify({ image: imageB64, mode, subject, category })
      });
      if (resultsEl) {
        resultsEl.style.display = "block";
        const faces = res.faces || [];
        const sum = res.summary || {};
        resultsEl.innerHTML = `
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;flex-wrap:wrap;gap:6px;">
            <strong>Group Scan Summary</strong>
            <span style="font-size:12px;color:var(--text-muted);">Total: ${sum.total_faces || 0} • Marked: ${sum.marked || 0} • Already: ${sum.already_marked || 0} • Unknown: ${sum.unknown || 0}</span>
          </div>
          ${faces.length ? faces.map((f) => `
            <div class="list-row-item">
              <span><strong>${Features.escapeHtml(f.name)}</strong> ${f.employee_code ? `<code style="color:var(--accent);font-size:11px;">${Features.escapeHtml(f.employee_code)}</code>` : ""}</span>
              <span class="badge ${f.matched ? (f.action === "UNKNOWN" ? "badge-danger" : "badge-success") : "badge-danger"}">${Features.escapeHtml(f.matched ? (f.shift_status || f.action) : "Unknown")}</span>
            </div>
          `).join("") : `<div style="color:var(--text-dim);font-size:13px;">${Features.escapeHtml(res.message || "No faces detected.")}</div>`}
        `;
      }
      const mirrorCoords = Boolean(fromCamera) && this.currentFacingMode !== "environment";
      const matchedNames = (res.faces || []).filter((f) => f.matched && f.name).map((f) => f.name);
      this.drawBoundingBoxes(res.faces || [], res.image_size, mirrorCoords);
      if (matchedNames.length) {
        this.showLiveNameBanner(matchedNames.join(", "), `${matchedNames.length} face(s) recognized`, "success");
      }
      if (res.success) {
        API.showToast(res.message, "success");
        this.speak(`Group scan complete. ${res.summary?.marked || 0} marked present.`);
      } else {
        API.showToast(res.message || "No faces found.", "warning");
      }
    } catch {
      API.showToast("Group scan failed.", "error");
    } finally {
      if (statusText) statusText.textContent = this.isScanning ? "Scanner Active" : "Camera Off";
    }
  },

  showLiveNameBanner(nameText, subText = "", variant = "success") {
    const banner = document.getElementById("scanner-live-name");
    if (!banner) return;
    clearTimeout(this._nameBannerTimer);
    const esc = (v) => (typeof Features !== "undefined" ? Features.escapeHtml(v) : String(v ?? ""));
    banner.className = `scanner-live-name-banner banner-${variant}`;
    banner.innerHTML = `
      <span class="live-name-main">${esc(nameText)}</span>
      ${subText ? `<span class="live-name-sub">${esc(subText)}</span>` : ""}
    `;
    banner.style.display = "flex";
    this._nameBannerTimer = setTimeout(() => {
      banner.style.display = "none";
    }, 4500);
  },

  drawBoundingBoxes(faces, imageSize, mirrorX = (this.currentFacingMode !== "environment")) {
    const canvas = document.getElementById("scanner-canvas");
    if (!canvas || !imageSize || !imageSize.width) return;
    clearTimeout(this._boxTimer);
    canvas.width = imageSize.width;
    canvas.height = imageSize.height;
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.font = "bold 15px Inter, sans-serif";
    faces.forEach((f) => {
      if (!f.box) return;
      const [top, right, bottom, left] = f.box;
      const drawLeft = mirrorX ? (imageSize.width - right) : left;
      const boxW = right - left;
      const boxH = bottom - top;
      const color = !f.matched
        ? "#ef4444"
        : (f.status === "already_marked" || f.status === "completed_today")
          ? "#f59e0b"
          : "#10b981";
      ctx.strokeStyle = color;
      ctx.lineWidth = 3;
      ctx.strokeRect(drawLeft, top, boxW, boxH);

      const label = f.matched ? (f.name || "Matched User") : "Unknown Person";
      const textW = ctx.measureText(label).width;
      const pillW = Math.max(boxW, textW + 18);
      const pillH = 26;
      const pillX = Math.max(4, Math.min(drawLeft, imageSize.width - pillW - 4));
      const pillY = top >= pillH + 6 ? top - pillH - 2 : bottom + 2;

      ctx.fillStyle = color;
      ctx.fillRect(pillX, pillY, pillW, pillH);
      ctx.fillStyle = "#ffffff";
      ctx.fillText(label, pillX + 9, pillY + 18);
    });
    this._boxTimer = setTimeout(() => ctx.clearRect(0, 0, canvas.width, canvas.height), 4500);
  },

  async flipCamera() {
    this.currentFacingMode = this.currentFacingMode === "user" ? "environment" : "user";
    const label = document.getElementById("flip-camera-label");
    if (label) {
      label.textContent = this.currentFacingMode === "environment" ? "Rear Cam" : "Front Cam";
    }

    API.showToast(`Switched to ${this.currentFacingMode === "environment" ? "Rear (Back)" : "Front (Selfie)"} Camera`, "info");

    if (this.isScanning) {
      // Restart camera with new facing mode
      this.stopCamera();
      await this.startCamera();
    }
  },

  async startCamera() {
    const video = document.getElementById("camera-video");
    const canvas = document.getElementById("scanner-canvas");
    const btnToggle = document.getElementById("btn-toggle-camera");
    const statusText = document.getElementById("scanner-status-text");

    // Manage mirroring: rear camera should not be mirrored
    if (this.currentFacingMode === "environment") {
      if (video) video.classList.add("camera-rear");
      if (canvas) canvas.classList.add("camera-rear");
    } else {
      if (video) video.classList.remove("camera-rear");
      if (canvas) canvas.classList.remove("camera-rear");
    }

    try {
      this.videoStream = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: this.currentFacingMode },
        audio: false
      });
      video.srcObject = this.videoStream;
      await video.play();

      this.isScanning = true;
      if (btnToggle) {
        btnToggle.textContent = "Stop Camera";
        btnToggle.className = "btn btn-danger";
      }
      if (statusText) statusText.textContent = "Scanner Active - Looking for Faces";

      // Start automatic scan loop every 2.5 seconds
      this.scanInterval = setInterval(() => {
        if (!this.scanCooldown) {
          this.performScan();
        }
      }, 2500);

    } catch (err) {
      console.error("Camera access error:", err);
      API.showToast("Could not access camera. Please allow camera permissions.", "error");
      if (statusText) statusText.textContent = "Camera Permission Denied";
    }
  },

  stopCamera() {
    if (this.scanInterval) {
      clearInterval(this.scanInterval);
      this.scanInterval = null;
    }

    if (this.videoStream) {
      this.videoStream.getTracks().forEach(track => track.stop());
      this.videoStream = null;
    }

    const video = document.getElementById("camera-video");
    if (video) video.srcObject = null;

    this.isScanning = false;
    const btnToggle = document.getElementById("btn-toggle-camera");
    if (btnToggle) {
      btnToggle.textContent = "Start Camera";
      btnToggle.className = "btn btn-primary";
    }

    const statusText = document.getElementById("scanner-status-text");
    if (statusText) statusText.textContent = "Camera Off";
  },

  captureFrame() {
    const video = document.getElementById("camera-video");
    if (!video || !video.videoWidth) return null;

    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/jpeg", 0.85);
  },

  async performScan() {
    const frameB64 = this.captureFrame();
    if (!frameB64) return;

    const mode = document.getElementById("scanner-mode")?.value || "auto";
    const subject = document.getElementById("scanner-subject")?.value || "General";
    const category = document.getElementById("scanner-category")?.value || "Classroom Lecture";

    const feedbackBox = document.getElementById("scanner-feedback");
    const statusText = document.getElementById("scanner-status-text");

    try {
      if (statusText) statusText.textContent = "Analyzing Biometrics & Liveness...";

      const res = await API.request("/api/attendance/scan", {
        method: "POST",
        body: JSON.stringify({
          image: frameB64,
          mode: mode,
          subject: subject,
          category: category
        })
      });

      this.handleScanResult(res);

    } catch (err) {
      console.error("Scan error:", err);
    }
  },

  handleScanResult(res) {
    const feedbackBox = document.getElementById("scanner-feedback");
    const statusText = document.getElementById("scanner-status-text");
    if (!feedbackBox) return;

    // Reset feedback box state
    feedbackBox.className = "feedback-box";

    if (!res.success) {
      if (res.status === "no_face") {
        if (statusText) statusText.textContent = "Scanning... Position face inside reticle";
        return;
      }

      if (res.status === "spoof_warning") {
        if (statusText) statusText.textContent = "Liveness Check Failed — Hold Steady";
        this.showLiveNameBanner("Liveness Check Failed", res.message, "danger");
        feedbackBox.classList.add("state-danger");
        feedbackBox.innerHTML = `
          <div class="feedback-icon" style="background: var(--danger-light); color: var(--danger);">
            <svg viewBox="0 0 24 24"><path d="M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
          </div>
          <h3 style="color: var(--danger); margin-bottom: 6px;">Liveness Check Failed</h3>
          <p style="font-size: 13.5px; color: var(--text-muted);">${res.message}</p>
        `;
        this.playTone(300, "sawtooth");
        this.cooldown(3000);
        return;
      }

      if (res.status === "unknown_person") {
        if (statusText) statusText.textContent = "Unknown Face — Not Enrolled";
        if (res.bounding_box && res.image_size) {
          this.drawBoundingBoxes([{ box: res.bounding_box, matched: false, name: "Unknown" }], res.image_size);
        }
        this.showLiveNameBanner("Unknown Person", "Face not registered in directory", "danger");
        feedbackBox.classList.add("state-danger");
        feedbackBox.innerHTML = `
          <div class="feedback-icon" style="background: var(--danger-light); color: var(--danger);">
            <svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="5"/><path d="M20 21a8 8 0 00-16 0"/><line x1="18" y1="8" x2="23" y2="13"/><line x1="23" y1="8" x2="18" y2="13"/></svg>
          </div>
          <h3 style="color: var(--danger); margin-bottom: 6px;">Unknown Person</h3>
          <p style="font-size: 13.5px; color: var(--text-muted);">${res.message}</p>
        `;
        this.playTone(350, "sine");
        this.cooldown(3000);
        return;
      }
    }

    // Success response handling
    const emp = res.employee || {};
    const photoUrl = emp.profile_photo_path ? `/${emp.profile_photo_path}` : 'data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="%236366f1"><circle cx="12" cy="8" r="5"/><path d="M20 21a8 8 0 00-16 0"/></svg>';

    if (emp.full_name && res.bounding_box && res.image_size) {
      const boxLabel = res.status === "already_marked" || res.status === "completed_today"
        ? `${emp.full_name} • Recorded`
        : `${emp.full_name}${res.shift_status ? ` • ${res.shift_status}` : ""}`;
      this.drawBoundingBoxes([{ box: res.bounding_box, matched: true, name: boxLabel, status: res.status }], res.image_size);
    }

    if (res.status === "check_in_success") {
      if (statusText) statusText.textContent = `Recognized: ${emp.full_name} (${res.shift_status})`;
      this.showLiveNameBanner(emp.full_name, `${emp.employee_code || ""} • ${res.shift_status} Check-In (${res.check_in_time})`, "success");
      feedbackBox.classList.add("state-success");
      const isLate = res.shift_status === "Late";
      feedbackBox.innerHTML = `
        <div class="feedback-icon" style="background: var(--success-light); color: var(--success);">
          <svg viewBox="0 0 24 24"><path d="M22 11.08V12a10 10 0 11-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg>
        </div>
        <h3 style="color: var(--success); margin-bottom: 4px;">Attendance Marked!</h3>
        <p style="font-size: 13px; color: var(--text-muted);">${res.message}</p>
        <div class="matched-user-badge">
          <div class="matched-avatar"><img src="${photoUrl}" alt="${emp.full_name}"></div>
          <div style="text-align: left; flex: 1;">
            <div style="font-weight: 700; font-size: 15px; color: #fff;">${emp.full_name}</div>
            <div style="font-size: 12px; color: var(--text-muted);">${emp.employee_code} • ${emp.department_name || 'Staff'}</div>
            <div style="margin-top: 4px;">
              <span class="badge ${isLate ? 'badge-warning' : 'badge-success'}">${res.shift_status} Check-In (${res.check_in_time})</span>
            </div>
          </div>
        </div>
      `;
      this.playTone(880, "sine");
      this.speak(`Marked present, ${emp.full_name}, ${res.shift_status}`);
      API.showToast(`Checked in: ${emp.full_name}`, "success");
      this.cooldown(4500);

    } else if (res.status === "check_out_success") {
      if (statusText) statusText.textContent = `Recognized: ${emp.full_name} (Checked Out)`;
      this.showLiveNameBanner(emp.full_name, `${emp.employee_code || ""} • Out ${res.check_out_time}`, "success");
      feedbackBox.classList.add("state-success");
      feedbackBox.innerHTML = `
        <div class="feedback-icon" style="background: var(--accent-light); color: var(--accent);">
          <svg viewBox="0 0 24 24"><path d="M9 21H5a2 2 0 01-2-2V5a2 2 0 012-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>
        </div>
        <h3 style="color: var(--accent); margin-bottom: 4px;">Check-Out Recorded!</h3>
        <p style="font-size: 13px; color: var(--text-muted);">${res.message}</p>
        <div class="matched-user-badge">
          <div class="matched-avatar"><img src="${photoUrl}" alt="${emp.full_name}"></div>
          <div style="text-align: left; flex: 1;">
            <div style="font-weight: 700; font-size: 15px; color: #fff;">${emp.full_name}</div>
            <div style="font-size: 12px; color: var(--text-muted);">${emp.employee_code} • Out at ${res.check_out_time}</div>
            <div style="margin-top: 4px;">
              <span class="badge badge-purple">Duration: ${res.duration_formatted}</span>
            </div>
          </div>
        </div>
      `;
      this.playTone(700, "sine");
      this.speak(`Checked out, ${emp.full_name}`);
      API.showToast(`Checked out: ${emp.full_name}`, "success");
      this.cooldown(4500);

    } else if (res.status === "already_marked" || res.status === "completed_today") {
      if (statusText) statusText.textContent = `Recognized: ${emp.full_name} (Already Recorded)`;
      this.showLiveNameBanner(emp.full_name, `${emp.employee_code || ""} • Already Marked Today`, "warning");
      feedbackBox.classList.add("state-warning");
      feedbackBox.innerHTML = `
        <div class="feedback-icon" style="background: var(--warning-light); color: var(--warning);">
          <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
        </div>
        <h3 style="color: var(--warning); margin-bottom: 4px;">Already Recorded</h3>
        <p style="font-size: 13px; color: var(--text-muted);">${res.message}</p>
        <div class="matched-user-badge">
          <div class="matched-avatar"><img src="${photoUrl}" alt="${emp.full_name}"></div>
          <div style="text-align: left; flex: 1;">
            <div style="font-weight: 700; font-size: 15px; color: #fff;">${emp.full_name}</div>
            <div style="font-size: 12px; color: var(--text-muted);">${emp.employee_code} • Status: ${res.shift_status || 'Marked'}</div>
          </div>
        </div>
      `;
      this.cooldown(3000);
    }
  },

  cooldown(ms = 3000) {
    this.scanCooldown = true;
    setTimeout(() => {
      this.scanCooldown = false;
    }, ms);
  },

  playTone(freq = 600, type = "sine") {
    try {
      const audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();
      osc.type = type;
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.08, audioCtx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.0001, audioCtx.currentTime + 0.35);
      osc.connect(gain);
      gain.connect(audioCtx.destination);
      osc.start();
      osc.stop(audioCtx.currentTime + 0.35);
    } catch {}
  }
};

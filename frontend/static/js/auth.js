/**
 * Authentication, 2-Step OTP Verification & Forgot Password Controller
 */
const Auth = {
  currentUser: null,
  selectedLoginRole: "",
  selectedForgotRole: "",
  selectedLoginChannel: "auto",
  selectedForgotChannel: "auto",
  loginChallengeId: null,
  forgotChallengeId: null,
  loginCurrentChannel: "email",
  forgotCurrentChannel: "email",
  forgotResetToken: null,
  timers: {
    loginExpiry: null,
    loginResend: null,
    forgotExpiry: null,
    forgotResend: null
  },

  init() {
    this.currentUser = API.getUser();
    this.bindEvents();

    if (this.currentUser && API.getToken()) {
      this.applyUserState(this.currentUser);
    } else {
      this.showLogin();
    }

    window.addEventListener("auth:expired", () => {
      this.showLogin("Session expired. Please log in again.");
    });
  },

  bindEvents() {
    // Role tabs on Login screen
    this.bindRoleTabs("login-role-tabs", (role) => {
      this.selectedLoginRole = role;
    });

    // Role tabs on Forgot Password screen
    this.bindRoleTabs("forgot-role-tabs", (role) => {
      this.selectedForgotRole = role;
    });

    // Delivery channel tabs (Auto / Email / Phone SMS)
    this.bindChannelTabs("login-channel-tabs", (ch) => {
      this.selectedLoginChannel = ch;
    });
    this.bindChannelTabs("forgot-channel-tabs", (ch) => {
      this.selectedForgotChannel = ch;
    });

    // 6-digit OTP input behaviors
    this.bindOtpInputs("login-otp-inputs");
    this.bindOtpInputs("forgot-otp-inputs");

    // Password show/hide toggles for Forgot Password reset form
    document.querySelectorAll(".btn-password-toggle[data-toggle-target]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = document.getElementById(btn.dataset.toggleTarget);
        if (!target) return;
        const isPwd = target.type === "password";
        target.type = isPwd ? "text" : "password";
        const svg = btn.querySelector("svg");
        if (svg) {
          svg.innerHTML = isPwd
            ? `<path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"></path><line x1="1" y1="1" x2="23" y2="23"></line>`
            : `<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle>`;
        }
      });
    });

    // Open Forgot Password view
    const btnOpenForgot = document.getElementById("btn-open-forgot");
    if (btnOpenForgot) {
      btnOpenForgot.addEventListener("click", () => this.showForgotView());
    }

    // Back buttons
    const btnLoginOtpBack = document.getElementById("btn-login-otp-back");
    if (btnLoginOtpBack) {
      btnLoginOtpBack.addEventListener("click", () => {
        this.clearTimers("login");
        this.loginChallengeId = null;
        this.switchAuthView("login");
      });
    }

    const btnForgotBack = document.getElementById("btn-forgot-back");
    if (btnForgotBack) {
      btnForgotBack.addEventListener("click", () => {
        this.clearTimers("forgot");
        this.forgotChallengeId = null;
        this.forgotResetToken = null;
        this.switchAuthView("login");
      });
    }

    // 1. Login Form Submit (Password -> Request OTP)
    const loginForm = document.getElementById("login-form");
    if (loginForm) {
      loginForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        this.clearAlerts();
        const username = document.getElementById("login-username").value.trim();
        const password = document.getElementById("login-password").value;
        const submitBtn = document.getElementById("btn-login-submit");
        this.setButtonLoading(submitBtn, true, "Verifying...");

        try {
          const rememberEl = document.getElementById("login-remember-device");
          const remember_me = rememberEl ? Boolean(rememberEl.checked) : true;
          this.pendingRememberMe = remember_me;
          const payload = { username, password, require_otp: true, channel: this.selectedLoginChannel || "auto", remember_me };
          if (this.selectedLoginRole) payload.role = this.selectedLoginRole;

          const res = await API.request("/api/auth/login", {
            method: "POST",
            body: JSON.stringify(payload)
          });

          if (res.success && res.otp_required) {
            this.loginChallengeId = res.challenge_id;
            this.showLoginOtpView(res);
          } else if (res.success && res.token) {
            this.completeLogin(res);
          } else {
            this.showError(res.message || "Invalid username or password.");
          }
        } catch (err) {
          this.showError(err.message || "Failed to communicate with authentication server.");
        } finally {
          this.setButtonLoading(submitBtn, false, "Continue with OTP");
        }
      });
    }

    // 2. Login OTP Verify
    const loginOtpForm = document.getElementById("login-otp-form");
    if (loginOtpForm) {
      loginOtpForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        this.clearAlerts();
        const otp = this.getOtpValue("login-otp-inputs");
        if (otp.length !== 6) {
          this.showError("Please enter the complete 6-digit OTP code.");
          return;
        }
        const btn = document.getElementById("btn-login-verify-otp");
        this.setButtonLoading(btn, true, "Verifying OTP...");

        try {
          const rememberEl = document.getElementById("login-remember-device");
          const remember_me = typeof this.pendingRememberMe === "boolean"
            ? this.pendingRememberMe
            : (rememberEl ? Boolean(rememberEl.checked) : true);
          const res = await API.request("/api/auth/login/verify-otp", {
            method: "POST",
            body: JSON.stringify({ challenge_id: this.loginChallengeId, otp, remember_me })
          });

          if (res.success && res.token) {
            this.clearTimers("login");
            this.loginChallengeId = null;
            this.completeLogin(res);
          } else {
            this.showError(res.message || "Invalid OTP code.");
          }
        } catch (err) {
          this.showError(err.message || "OTP verification failed.");
        } finally {
          this.setButtonLoading(btn, false, "Verify & Sign In");
        }
      });
    }

    // 3. Login OTP Resend & Channel Switch
    const btnLoginResend = document.getElementById("btn-login-resend-otp");
    if (btnLoginResend) {
      btnLoginResend.addEventListener("click", () => this.resendOtp("login", this.loginCurrentChannel));
    }
    const btnLoginSwitch = document.getElementById("btn-login-switch-channel");
    if (btnLoginSwitch) {
      btnLoginSwitch.addEventListener("click", () => {
        const nextCh = btnLoginSwitch.dataset.nextChannel;
        if (nextCh) this.resendOtp("login", nextCh);
      });
    }

    // 4. Forgot Password Step 1: Request OTP
    const forgotReqForm = document.getElementById("forgot-request-form");
    if (forgotReqForm) {
      forgotReqForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        this.clearAlerts();
        const identifier = document.getElementById("forgot-identifier").value.trim();
        const btn = document.getElementById("btn-forgot-send-otp");
        this.setButtonLoading(btn, true, "Sending OTP...");

        try {
          const payload = { identifier, channel: this.selectedForgotChannel || "auto" };
          if (this.selectedForgotRole) payload.role = this.selectedForgotRole;

          const res = await API.request("/api/auth/forgot-password/request-otp", {
            method: "POST",
            body: JSON.stringify(payload)
          });

          if (res.success) {
            this.forgotChallengeId = res.challenge_id;
            this.showForgotOtpStep(res);
          } else {
            this.showError(res.message || "Could not send verification OTP.");
          }
        } catch (err) {
          this.showError(err.message || "Failed to request OTP.");
        } finally {
          this.setButtonLoading(btn, false, "Send Verification OTP");
        }
      });
    }

    // 5. Forgot Password Step 2: Resend OTP & Channel Switch
    const btnForgotResend = document.getElementById("btn-forgot-resend-otp");
    if (btnForgotResend) {
      btnForgotResend.addEventListener("click", () => this.resendOtp("forgot", this.forgotCurrentChannel));
    }
    const btnForgotSwitch = document.getElementById("btn-forgot-switch-channel");
    if (btnForgotSwitch) {
      btnForgotSwitch.addEventListener("click", () => {
        const nextCh = btnForgotSwitch.dataset.nextChannel;
        if (nextCh) this.resendOtp("forgot", nextCh);
      });
    }

    // 6. Forgot Password Step 2: Verify OTP
    const forgotVerifyForm = document.getElementById("forgot-verify-form");
    if (forgotVerifyForm) {
      forgotVerifyForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        this.clearAlerts();
        const otp = this.getOtpValue("forgot-otp-inputs");
        if (otp.length !== 6) {
          this.showError("Please enter the complete 6-digit OTP code.");
          return;
        }
        const btn = document.getElementById("btn-forgot-verify-otp");
        this.setButtonLoading(btn, true, "Verifying OTP...");

        try {
          const res = await API.request("/api/auth/forgot-password/verify-otp", {
            method: "POST",
            body: JSON.stringify({ challenge_id: this.forgotChallengeId, otp })
          });
          if (res.success && res.reset_token) {
            this.clearTimers("forgot");
            this.forgotResetToken = res.reset_token;
            this.showForgotResetStep(res);
          } else {
            this.showError(res.message || "Invalid OTP code.");
          }
        } catch (err) {
          this.showError(err.message || "OTP verification failed.");
        } finally {
          this.setButtonLoading(btn, false, "Verify OTP");
        }
      });
    }

    // 7. Forgot Password Step 3: Set New Password
    const forgotResetForm = document.getElementById("forgot-reset-form");
    if (forgotResetForm) {
      forgotResetForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        this.clearAlerts();
        const newPassword = document.getElementById("forgot-new-password").value;
        const confirmPassword = document.getElementById("forgot-confirm-password").value;

        if (newPassword.length < 6) {
          this.showError("New password must be at least 6 characters long.");
          return;
        }
        if (newPassword !== confirmPassword) {
          this.showError("Passwords do not match. Please verify.");
          return;
        }

        const btn = document.getElementById("btn-forgot-reset-submit");
        this.setButtonLoading(btn, true, "Resetting Password...");

        try {
          const res = await API.request("/api/auth/forgot-password/reset", {
            method: "POST",
            body: JSON.stringify({
              reset_token: this.forgotResetToken,
              new_password: newPassword,
              confirm_password: confirmPassword
            })
          });
          if (res.success) {
            this.forgotChallengeId = null;
            this.forgotResetToken = null;
            this.switchAuthView("login");
            this.showSuccess(res.message || "Password reset successfully! Please sign in.");
            const pInput = document.getElementById("login-password");
            if (pInput) pInput.value = "";
            API.showToast("Password updated successfully!", "success");
          } else {
            this.showError(res.message || "Could not reset password.");
          }
        } catch (err) {
          this.showError(err.message || "Failed to reset password.");
        } finally {
          this.setButtonLoading(btn, false, "Reset Password");
        }
      });
    }

    // Logout button
    const logoutBtn = document.getElementById("btn-logout");
    if (logoutBtn) {
      logoutBtn.addEventListener("click", async () => {
        try {
          await API.request("/api/auth/logout", { method: "POST" });
        } catch {}
        API.clearSession();
        this.currentUser = null;
        this.showLogin();
      });
    }
  },

  async logoutAllDevices() {
    if (!confirm("Sign out of every phone and browser currently logged into your account?")) return;
    try {
      const res = await API.request("/api/auth/logout-all", { method: "POST" });
      API.clearSession();
      this.currentUser = null;
      this.showLogin();
      this.showSuccess(res.message || "Signed out of all devices.");
      API.showToast("Signed out of all devices.", "success");
    } catch (err) {
      API.showToast(err.message || "Could not sign out all devices.", "error");
    }
  },

  completeLogin(res) {
    const remember = res.remember_me !== false;
    API.setToken(res.token, remember);
    API.setUser(res.user, remember);
    this.currentUser = res.user;
    this.applyUserState(res.user);
    this.hideLogin();
    const daysMsg = remember && res.expires_in_hours ? ` (stays signed in for ${Math.round(res.expires_in_hours / 24)}d)` : "";
    API.showToast(`Welcome back, ${res.user.full_name}!${daysMsg}`, "success");
    window.dispatchEvent(new CustomEvent("app:ready"));
  },

  bindRoleTabs(containerId, onSelect) {
    const container = document.getElementById(containerId);
    if (!container) return;
    container.querySelectorAll(".role-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        container.querySelectorAll(".role-chip").forEach((c) => c.classList.remove("active"));
        chip.classList.add("active");
        onSelect(chip.dataset.role || "");
      });
    });
  },

  bindChannelTabs(containerId, onSelect) {
    const container = document.getElementById(containerId);
    if (!container) return;
    container.querySelectorAll(".role-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        container.querySelectorAll(".role-chip").forEach((c) => c.classList.remove("active"));
        chip.classList.add("active");
        onSelect(chip.dataset.channel || "auto");
      });
    });
  },

  async resendOtp(prefix, channel) {
    const isLogin = prefix === "login";
    const challengeId = isLogin ? this.loginChallengeId : this.forgotChallengeId;
    if (!challengeId) return;
    const btn = document.getElementById(isLogin ? "btn-login-resend-otp" : "btn-forgot-resend-otp");
    this.clearAlerts();
    if (btn) btn.disabled = true;

    try {
      const endpoint = isLogin ? "/api/auth/login/resend-otp" : "/api/auth/forgot-password/resend-otp";
      const res = await API.request(endpoint, {
        method: "POST",
        body: JSON.stringify({ challenge_id: challengeId, channel })
      });
      if (res.success) {
        this.showSuccess(res.message || "A new OTP has been sent.");
        if (isLogin) {
          this.applyOtpChallengeMeta("login", res);
        } else {
          this.applyOtpChallengeMeta("forgot", res);
        }
        this.clearOtpInputs(isLogin ? "login-otp-inputs" : "forgot-otp-inputs");
        this.startTimers(prefix, res.expires_in || 300, res.resend_cooldown || 30);
      } else {
        this.showError(res.message || "Unable to resend OTP.");
        if (res.retry_after) {
          this.startResendCooldown(prefix, res.retry_after);
        } else if (btn) {
          btn.disabled = false;
        }
      }
    } catch (err) {
      this.showError(err.message || "Unable to resend OTP.");
      if (btn) btn.disabled = false;
    }
  },

  applyOtpChallengeMeta(prefix, res) {
    const isLogin = prefix === "login";
    const ch = res.channel || "email";
    const chLabel = res.channel_label || (ch === "sms" ? "Phone (SMS)" : "Email");
    const target = res.masked_contact || res.masked_email || res.masked_phone || "your registered contact";

    if (isLogin) {
      this.loginCurrentChannel = ch;
      const badge = document.getElementById("login-otp-role-badge");
      if (badge) badge.textContent = `${res.role_label || "Account"} • ${chLabel} OTP`;
      const sub = document.getElementById("login-otp-subtitle");
      if (sub) {
        sub.textContent = res.delivery_channel === ch
          ? `Enter the 6-digit ${chLabel} OTP sent to ${target}.`
          : `Complete 2-step verification for ${res.full_name || res.username} (${chLabel}: ${target}).`;
      }
      this.updateDemoOtpBox("login-otp-demo-box", "login-otp-demo-code", res.demo_otp, "login-otp-demo-label", ch);
    } else {
      this.forgotCurrentChannel = ch;
      const badge = document.getElementById("forgot-otp-role-badge");
      if (badge) badge.textContent = `${res.role_label || "Account"} • ${res.username} (${chLabel})`;
      const info = document.getElementById("forgot-otp-info");
      if (info) {
        info.textContent = res.delivery_channel === ch
          ? `Enter the 6-digit ${chLabel} OTP sent to ${target}.`
          : `Verify your identity via ${chLabel} (${target}) using the 6-digit OTP below.`;
      }
      this.updateDemoOtpBox("forgot-otp-demo-box", "forgot-otp-demo-code", res.demo_otp, "forgot-otp-demo-label", ch);
    }

    const switchBtn = document.getElementById(isLogin ? "btn-login-switch-channel" : "btn-forgot-switch-channel");
    if (switchBtn) {
      const avail = res.available_channels || {};
      const alt = ch === "sms" ? "email" : "sms";
      if (avail[alt]) {
        switchBtn.style.display = "inline-block";
        switchBtn.dataset.nextChannel = alt;
        switchBtn.textContent = alt === "sms"
          ? `Send via Phone SMS instead (${res.masked_phone || "SMS"})`
          : `Send via Email instead (${res.masked_email || "Email"})`;
      } else {
        switchBtn.style.display = "none";
      }
    }
  },

  bindOtpInputs(containerId) {
    const container = document.getElementById(containerId);
    if (!container) return;
    const digits = Array.from(container.querySelectorAll(".otp-digit"));

    digits.forEach((input, idx) => {
      input.addEventListener("input", (e) => {
        const cleaned = e.target.value.replace(/\D/g, "");
        e.target.value = cleaned.slice(-1);
        if (e.target.value && idx < digits.length - 1) {
          digits[idx + 1].focus();
        }
      });

      input.addEventListener("keydown", (e) => {
        if (e.key === "Backspace" && !e.target.value && idx > 0) {
          digits[idx - 1].focus();
        } else if (e.key === "ArrowLeft" && idx > 0) {
          digits[idx - 1].focus();
        } else if (e.key === "ArrowRight" && idx < digits.length - 1) {
          digits[idx + 1].focus();
        }
      });

      input.addEventListener("paste", (e) => {
        e.preventDefault();
        const text = (e.clipboardData || window.clipboardData).getData("text").replace(/\D/g, "").slice(0, 6);
        if (!text) return;
        digits.forEach((d, i) => {
          d.value = text[i] || "";
        });
        const focusIdx = Math.min(text.length, digits.length - 1);
        digits[focusIdx].focus();
      });
    });
  },

  getOtpValue(containerId) {
    const container = document.getElementById(containerId);
    if (!container) return "";
    return Array.from(container.querySelectorAll(".otp-digit")).map((d) => d.value.trim()).join("");
  },

  clearOtpInputs(containerId) {
    const container = document.getElementById(containerId);
    if (!container) return;
    const digits = Array.from(container.querySelectorAll(".otp-digit"));
    digits.forEach((d) => (d.value = ""));
    if (digits[0]) setTimeout(() => digits[0].focus(), 60);
  },

  switchAuthView(view) {
    const views = {
      login: document.getElementById("auth-view-login"),
      loginOtp: document.getElementById("auth-view-login-otp"),
      forgot: document.getElementById("auth-view-forgot")
    };
    Object.entries(views).forEach(([key, el]) => {
      if (el) el.style.display = key === view ? "block" : "none";
    });
    this.clearAlerts();
  },

  showLoginOtpView(res) {
    this.switchAuthView("loginOtp");
    this.applyOtpChallengeMeta("login", res);
    this.clearOtpInputs("login-otp-inputs");
    this.startTimers("login", res.expires_in || 300, res.resend_cooldown || 30);
  },

  showForgotView() {
    this.clearTimers("forgot");
    this.forgotChallengeId = null;
    this.forgotResetToken = null;
    this.switchAuthView("forgot");
    this.setForgotStep(1);
    const idInput = document.getElementById("forgot-identifier");
    const loginUser = document.getElementById("login-username");
    if (idInput) {
      idInput.value = loginUser ? loginUser.value.trim() : "";
      setTimeout(() => idInput.focus(), 50);
    }
    const newPwd = document.getElementById("forgot-new-password");
    const confPwd = document.getElementById("forgot-confirm-password");
    if (newPwd) { newPwd.value = ""; newPwd.type = "password"; }
    if (confPwd) { confPwd.value = ""; confPwd.type = "password"; }
    this.updateDemoOtpBox("forgot-otp-demo-box", "forgot-otp-demo-code", null);
  },

  showForgotOtpStep(res) {
    this.setForgotStep(2);
    this.applyOtpChallengeMeta("forgot", res);
    this.clearOtpInputs("forgot-otp-inputs");
    this.startTimers("forgot", res.expires_in || 300, res.resend_cooldown || 30);
  },

  showForgotResetStep(res) {
    this.setForgotStep(3);
    const sub = document.getElementById("forgot-subtitle");
    if (sub) sub.textContent = `OTP verified for ${res.username} (${res.role_label}). Choose a new password.`;
    const newPwd = document.getElementById("forgot-new-password");
    if (newPwd) setTimeout(() => newPwd.focus(), 50);
  },

  setForgotStep(step) {
    const reqForm = document.getElementById("forgot-request-form");
    const verifyForm = document.getElementById("forgot-verify-form");
    const resetForm = document.getElementById("forgot-reset-form");
    const sub = document.getElementById("forgot-subtitle");

    if (reqForm) reqForm.style.display = step === 1 ? "block" : "none";
    if (verifyForm) verifyForm.style.display = step === 2 ? "block" : "none";
    if (resetForm) resetForm.style.display = step === 3 ? "block" : "none";

    if (sub) {
      if (step === 1) sub.textContent = "Verify your identity with an OTP to reset your password.";
      if (step === 2) sub.textContent = "Enter the 6-digit OTP to verify your account.";
    }

    document.querySelectorAll("#forgot-steps .auth-step").forEach((el) => {
      const s = Number(el.dataset.step);
      el.classList.toggle("active", s === step);
      el.classList.toggle("done", s < step);
    });
  },

  updateDemoOtpBox(boxId, codeId, demoOtp, labelId = null, channel = "email") {
    const box = document.getElementById(boxId);
    const code = document.getElementById(codeId);
    const lbl = labelId ? document.getElementById(labelId) : null;
    if (!box || !code) return;
    if (demoOtp) {
      code.textContent = demoOtp;
      if (lbl) {
        lbl.textContent = channel === "sms"
          ? "Demo Mode SMS OTP (Twilio SMS gateway not configured)"
          : "Demo Mode Email OTP (SMTP not configured)";
      }
      box.style.display = "block";
    } else {
      code.textContent = "";
      box.style.display = "none";
    }
  },

  startTimers(prefix, expiresIn, resendCooldown) {
    this.clearTimers(prefix);
    const timerEl = document.getElementById(prefix === "login" ? "login-otp-timer" : "forgot-otp-timer");
    let remaining = Number(expiresIn) || 300;

    const updateTimer = () => {
      if (!timerEl) return;
      if (remaining <= 0) {
        timerEl.textContent = "OTP expired";
        timerEl.classList.add("expired");
        clearInterval(this.timers[`${prefix}Expiry`]);
        return;
      }
      timerEl.classList.remove("expired");
      const m = String(Math.floor(remaining / 60)).padStart(2, "0");
      const s = String(remaining % 60).padStart(2, "0");
      timerEl.textContent = `Expires in ${m}:${s}`;
      remaining -= 1;
    };

    updateTimer();
    this.timers[`${prefix}Expiry`] = setInterval(updateTimer, 1000);
    this.startResendCooldown(prefix, resendCooldown);
  },

  startResendCooldown(prefix, seconds) {
    if (this.timers[`${prefix}Resend`]) clearInterval(this.timers[`${prefix}Resend`]);
    const btn = document.getElementById(prefix === "login" ? "btn-login-resend-otp" : "btn-forgot-resend-otp");
    if (!btn) return;
    let wait = Number(seconds) || 30;

    const updateBtn = () => {
      if (wait <= 0) {
        btn.disabled = false;
        btn.textContent = "Resend OTP";
        clearInterval(this.timers[`${prefix}Resend`]);
        return;
      }
      btn.disabled = true;
      btn.textContent = `Resend OTP (${wait}s)`;
      wait -= 1;
    };

    updateBtn();
    this.timers[`${prefix}Resend`] = setInterval(updateBtn, 1000);
  },

  clearTimers(prefix) {
    const keys = prefix
      ? [`${prefix}Expiry`, `${prefix}Resend`]
      : ["loginExpiry", "loginResend", "forgotExpiry", "forgotResend"];
    keys.forEach((k) => {
      if (this.timers[k]) {
        clearInterval(this.timers[k]);
        this.timers[k] = null;
      }
    });
  },

  clearAlerts() {
    const err = document.getElementById("login-error");
    const ok = document.getElementById("login-success");
    if (err) { err.textContent = ""; err.style.display = "none"; }
    if (ok) { ok.textContent = ""; ok.style.display = "none"; }
  },

  showError(msg) {
    const err = document.getElementById("login-error");
    const ok = document.getElementById("login-success");
    if (ok) ok.style.display = "none";
    if (err) { err.textContent = msg; err.style.display = "block"; }
  },

  showSuccess(msg) {
    const err = document.getElementById("login-error");
    const ok = document.getElementById("login-success");
    if (err) err.style.display = "none";
    if (ok) { ok.textContent = msg; ok.style.display = "block"; }
  },

  setButtonLoading(btn, loading, label) {
    if (!btn) return;
    btn.disabled = loading;
    btn.textContent = label;
  },

  applyUserState(user) {
    // Update user profile in sidebar
    const nameEl = document.getElementById("sidebar-user-name");
    const roleEl = document.getElementById("sidebar-user-role");
    const avatarEl = document.getElementById("sidebar-user-avatar");

    if (nameEl) nameEl.textContent = user.full_name || user.username;

    // Normalize role: handle teacher, faculty, hr, teacher_hr, staff
    const rawRole = (user.role || "").toLowerCase().trim();
    let normalizedRole = rawRole;
    if (["teacher", "faculty", "hr", "teacher_hr", "staff", "instructor", "professor"].includes(rawRole)) {
      normalizedRole = "teacher_hr";
    } else if (["student", "employee", "student_employee"].includes(rawRole)) {
      normalizedRole = "student_employee";
    } else if (rawRole === "admin" || rawRole === "administrator") {
      normalizedRole = "admin";
    }

    if (roleEl) {
      const roleTitles = {
        admin: "Administrator",
        teacher_hr: "Faculty / HR",
        student_employee: "Student / Employee"
      };
      roleEl.textContent = user.staff_role || roleTitles[normalizedRole] || user.role;
    }
    if (avatarEl && user.profile_photo_path) {
      avatarEl.innerHTML = `<img src="/${user.profile_photo_path}" alt="${user.full_name}">`;
    }

    // Apply role permissions to nav elements
    document.querySelectorAll("[data-permission]").forEach(el => {
      const permitted = el.dataset.permission.split(",").map(p => p.trim().toLowerCase());
      if (
        permitted.includes(normalizedRole) ||
        permitted.includes(rawRole) ||
        (normalizedRole === "teacher_hr" && (permitted.includes("teacher_hr") || permitted.includes("faculty") || permitted.includes("hr") || permitted.includes("teacher")))
      ) {
        el.style.display = "";
      } else {
        el.style.display = "none";
      }
    });

    // Default tab depending on role
    if (normalizedRole === "student_employee") {
      App.switchTab("records");
    } else {
      App.switchTab("dashboard");
    }
  },

  showLogin(msg = null) {
    this.clearTimers();
    this.loginChallengeId = null;
    this.forgotChallengeId = null;
    this.forgotResetToken = null;
    const overlay = document.getElementById("login-overlay");
    if (overlay) overlay.style.display = "flex";
    this.switchAuthView("login");
    const uInput = document.getElementById("login-username");
    const pInput = document.getElementById("login-password");
    if (uInput) uInput.value = "";
    if (pInput) { pInput.value = ""; pInput.type = "password"; }
    if (msg) this.showError(msg);
  },

  hideLogin() {
    this.clearTimers();
    const overlay = document.getElementById("login-overlay");
    if (overlay) overlay.style.display = "none";
  }
};

/* Boys House Party — sign in, registration, and first-run admin setup */
(() => {
  "use strict";

  const boot = window.__BHP_BOOT__ || {};
  const $ = (id) => document.getElementById(id);
  const tabs = $("auth-tabs");
  const kicker = $("auth-kicker");
  const title = $("auth-title");
  const subtitle = $("auth-sub");
  const privacy = $("auth-privacy");

  const copy = {
    signin: {
      kicker: "WELCOME BACK",
      title: "Sign in to the room",
      sub: "Use your account to add songs, chat and react with the house.",
    },
    register: {
      kicker: "JOIN THE HOUSE",
      title: "Create your account",
      sub: "Set up your listener profile. You’ll get a normal user account and your name will show on every song you add.",
    },
    setup: {
      kicker: "FIRST-TIME SETUP",
      title: "Set up the host account",
      sub: "This one-time step creates the admin account with your details. Everyone else who signs up afterwards gets a normal user account.",
    },
  };

  function showError(formName, message) {
    const el = $(`${formName}-error`);
    if (!el) return;
    el.textContent = message;
    el.hidden = !message;
  }

  async function postJson(path, payload) {
    let response;
    try {
      response = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(payload),
      });
    } catch {
      const error = new Error("Could not reach the room. Check your connection and try again.");
      error.status = 0;
      throw error;
    }
    let body = null;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    if (!response.ok) {
      const error = new Error((body && body.error) || "Something went wrong. Please try again.");
      error.status = response.status;
      error.code = body && body.code;
      error.field = body && body.field;
      throw error;
    }
    return body;
  }

  function setLoading(button, loading) {
    button.disabled = loading;
    button.classList.toggle("is-loading", loading);
    button.setAttribute("aria-busy", loading ? "true" : "false");
  }

  function switchTab(name) {
    const isSignin = name === "signin";
    $("tab-signin").classList.toggle("is-active", isSignin);
    $("tab-register").classList.toggle("is-active", !isSignin);
    $("tab-signin").setAttribute("aria-selected", String(isSignin));
    $("tab-register").setAttribute("aria-selected", String(!isSignin));
    $("signin-form").hidden = !isSignin;
    $("register-form").hidden = isSignin;
    $("setup-form").hidden = true;
    tabs.hidden = false;
    Object.assign(kicker, { textContent: isSignin ? copy.signin.kicker : copy.register.kicker });
    Object.assign(title, { textContent: isSignin ? copy.signin.title : copy.register.title });
    Object.assign(subtitle, { textContent: isSignin ? copy.signin.sub : copy.register.sub });
    privacy.hidden = false;
    showError("signin", "");
    showError("register", "");
    showError("setup", "");
    const focusId = isSignin ? "signin-identifier" : "register-display-name";
    $(focusId).focus();
  }

  function setupMode() {
    $("signin-form").hidden = true;
    $("register-form").hidden = true;
    $("setup-form").hidden = false;
    tabs.hidden = true;
    privacy.hidden = true;
    kicker.textContent = copy.setup.kicker;
    title.textContent = copy.setup.title;
    subtitle.textContent = copy.setup.sub;
    window.setTimeout(() => $("setup-password").focus(), 80);
  }

  function bindForm(formName, path, builder) {
    const form = $(`${formName}-form`);
    const button = $(`${formName}-submit`);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      showError(formName, "");
      if (button.disabled) return;
      const payload = builder();
      if (!payload) return;
      setLoading(button, true);
      try {
        await postJson(path, payload);
        window.location.assign("/");
      } catch (error) {
        showError(formName, error.message);
        setLoading(button, false);
      }
    });
  }

  $("tab-signin").addEventListener("click", () => switchTab("signin"));
  $("tab-register").addEventListener("click", () => switchTab("register"));

  bindForm("signin", "/api/auth/login", () => {
    const identifier = $("signin-identifier").value.trim();
    const password = $("signin-password").value;
    if (!identifier || !password) {
      showError("signin", "Enter your username/email and password.");
      return null;
    }
    return { identifier, password };
  });

  bindForm("register", "/api/auth/register", () => {
    const displayName = $("register-display-name").value.trim();
    const username = $("register-username").value.trim();
    const email = $("register-email").value.trim();
    const password = $("register-password").value;
    if (displayName.length < 2) {
      showError("register", "Tell us the name that should appear on your songs (at least 2 characters).");
      $("register-display-name").focus();
      return null;
    }
    if (!/^[a-zA-Z0-9_.-]{3,24}$/.test(username)) {
      showError("register", "Username must be 3–24 characters using letters, numbers, dots, dashes or underscores.");
      $("register-username").focus();
      return null;
    }
    if (password.length < 8) {
      showError("register", "Password needs at least 8 characters.");
      $("register-password").focus();
      return null;
    }
    return { display_name: displayName, username, email, password };
  });

  bindForm("setup", "/api/auth/setup", () => {
    const displayName = $("setup-display-name").value.trim();
    const username = $("setup-username").value.trim();
    const email = $("setup-email").value.trim();
    const password = $("setup-password").value;
    if (displayName.length < 2) {
      showError("setup", "Enter the admin name (at least 2 characters).");
      return null;
    }
    if (!/^[a-zA-Z0-9_.-]{3,24}$/.test(username)) {
      showError("setup", "Username must be 3–24 characters using letters, numbers, dots, dashes or underscores.");
      return null;
    }
    if (password.length < 8) {
      showError("setup", "Admin password needs at least 8 characters.");
      $("setup-password").focus();
      return null;
    }
    return { display_name: displayName, username, email, password };
  });

  document.querySelectorAll(".auth-form input").forEach((input) => {
    input.addEventListener("input", () => {
      const formName = input.form ? input.form.id.replace("-form", "") : "";
      if (formName) showError(formName, "");
    });
  });

  if (boot.setup_required) {
    setupMode();
  } else {
    switchTab("signin");
  }
})();

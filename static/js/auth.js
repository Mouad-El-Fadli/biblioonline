(() => {
  const root = document.querySelector("[data-auth-root]");
  if (!root) return;

  const stage = root.querySelector("[data-auth-stage]");
  const panels = Array.from(root.querySelectorAll("[data-auth-panel]"));
  const title = root.querySelector("[data-auth-title]");
  const subtitle = root.querySelector("[data-auth-subtitle]");
  const loginUrl = root.dataset.loginUrl;
  const registerUrl = root.dataset.registerUrl;
  const currentLoginUrl = root.dataset.currentLoginUrl;
  const currentRegisterUrl = root.dataset.currentRegisterUrl;
  let animationTimer;
  let copyTimer;
  let copyToken = 0;
  let transitionToken = 0;

  if (!stage || panels.length !== 2 || !title || !subtitle) return;

  const panelFor = (mode) => panels.find((panel) => panel.dataset.authPanel === mode);
  const motionIsReduced = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const currentMode = () => {
    const paths = [
      [loginUrl, "login"],
      [registerUrl, "register"],
      [currentLoginUrl, "login"],
      [currentRegisterUrl, "register"]
    ];
    const match = paths.find(([url]) => url && new URL(url, window.location.origin).pathname === window.location.pathname);
    return match ? match[1] : "register";
  };

  function setCopy(mode) {
    title.textContent = title.dataset[`${mode}Copy`];
    subtitle.textContent = subtitle.dataset[`${mode}Copy`];
    document.title = root.dataset[`${mode}PageTitle`] || document.title;
  }

  function setPanelState(activeMode) {
    panels.forEach((panel) => {
      const active = panel.dataset.authPanel === activeMode;
      panel.dataset.active = String(active);
      panel.setAttribute("aria-hidden", String(!active));
      panel.inert = !active;
    });
    root.dataset.authMode = activeMode;
    root.classList.toggle("is-login", activeMode === "login");
    root.classList.toggle("is-register", activeMode === "register");
  }

  function focusFirstField(panel) {
    panel.querySelector("input:not([type='hidden']):not([disabled]), select:not([disabled]), textarea:not([disabled])")?.focus();
  }

  function clearAnimationClasses() {
    panels.forEach((panel) => {
      panel.classList.remove(
        "is-entering",
        "is-entering-from-left",
        "is-entering-from-right",
        "is-exiting",
        "is-exiting-to-left",
        "is-exiting-to-right"
      );
    });
  }

  function switchMode(mode, { animate = true, focus = true } = {}) {
    const incoming = panelFor(mode);
    const outgoing = panelFor(root.dataset.authMode);
    if (!incoming || !outgoing || incoming === outgoing) return;

    window.clearTimeout(animationTimer);
    window.clearTimeout(copyTimer);
    transitionToken += 1;
    copyToken += 1;
    const activeTransition = transitionToken;
    const activeCopy = copyToken;
    clearAnimationClasses();
    title.classList.remove("is-fading");
    subtitle.classList.remove("is-fading");

    const shouldAnimate = animate && !motionIsReduced();
    const direction = mode === "register" ? "right" : "left";
    const previousDirection = direction === "right" ? "left" : "right";

    if (shouldAnimate) {
      stage.style.height = `${stage.getBoundingClientRect().height}px`;
      outgoing.classList.add("is-exiting", `is-exiting-to-${previousDirection}`);
      incoming.classList.add("is-entering", `is-entering-from-${direction}`);
      incoming.querySelectorAll("form > .mb-3").forEach((field, index) => {
        field.style.setProperty("--auth-field-delay", `${index * 60}ms`);
      });
      title.classList.add("is-fading");
      subtitle.classList.add("is-fading");
      copyTimer = window.setTimeout(() => {
        if (activeCopy !== copyToken) return;
        setCopy(mode);
        title.classList.remove("is-fading");
        subtitle.classList.remove("is-fading");
      }, 250);
    } else {
      setCopy(mode);
    }

    setPanelState(mode);

    if (!shouldAnimate) {
      stage.style.height = "auto";
      if (focus) focusFirstField(incoming);
      return;
    }

    window.requestAnimationFrame(() => {
      if (activeTransition === transitionToken) {
        stage.style.height = `${incoming.scrollHeight}px`;
      }
    });

    const stagger = Math.max(0, incoming.querySelectorAll("form > .mb-3").length - 1) * 60;
    animationTimer = window.setTimeout(() => {
      if (activeTransition !== transitionToken) return;
      clearAnimationClasses();
      incoming.querySelectorAll("form > .mb-3").forEach((field) => {
        field.style.removeProperty("--auth-field-delay");
      });
      stage.style.height = "auto";
      if (focus) focusFirstField(incoming);
    }, Math.max(500, 380 + stagger) + 50);
  }

  setPanelState(root.dataset.authMode === "register" ? "register" : "login");
  setCopy(root.dataset.authMode);

  root.addEventListener("click", (event) => {
    if (!(event.target instanceof Element)) return;
    const link = event.target.closest("[data-auth-switch]");
    if (!(link instanceof HTMLAnchorElement)) return;

    const mode = link.dataset.authSwitch;
    const targetUrl = mode === "login" ? loginUrl : registerUrl;
    if (!targetUrl || !panelFor(mode)) return;

    event.preventDefault();
    if (root.dataset.authMode === mode) return;
    window.history.pushState({ authMode: mode }, "", targetUrl);
    switchMode(mode);
  });

  window.addEventListener("popstate", (event) => {
    const mode = event.state?.authMode;
    switchMode(mode === "login" || mode === "register" ? mode : currentMode());
  });
})();

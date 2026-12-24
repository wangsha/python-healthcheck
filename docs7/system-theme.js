// Keep Docs7 in sync even if navigation resets the root class after startup.
(() => {
  const system = window.matchMedia("(prefers-color-scheme: dark)");
  const root = document.documentElement;
  let sessionOverride;
  let syncing = false;

  function syncTheme() {
    let preference = sessionOverride;
    try {
      preference = localStorage.getItem("theme");
    } catch {
      // Respect the toggle for this session when storage is blocked.
    }
    const dark = preference === "dark" || (preference !== "light" && system.matches);
    if (root.classList.contains("dark") === dark) return;
    root.classList.toggle("dark", dark);
    syncing = true;
    try {
      window.dispatchEvent(new Event("docs7-theme-change"));
    } finally {
      syncing = false;
    }
  }

  // Docs7 signals a manual toggle before it writes the saved preference.
  window.addEventListener("docs7-theme-change", () => {
    if (!syncing) sessionOverride = root.classList.contains("dark") ? "dark" : "light";
  });
  new MutationObserver(syncTheme).observe(root, {
    attributes: true,
    attributeFilter: ["class"],
  });
  system.addEventListener("change", syncTheme);
  window.addEventListener("pageshow", syncTheme);
  syncTheme();
})();

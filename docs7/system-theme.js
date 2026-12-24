// Recheck after Docs7 initializes and when Safari restores a cached page.
(() => {
  const system = window.matchMedia("(prefers-color-scheme: dark)");

  function syncTheme() {
    let preference;
    try {
      preference = localStorage.getItem("theme");
    } catch {
      // Storage can be unavailable in a restricted browsing context.
    }
    if (preference === "light" || preference === "dark") return;

    const root = document.documentElement;
    if (root.classList.contains("dark") === system.matches) return;
    root.classList.toggle("dark", system.matches);
    window.dispatchEvent(new Event("docs7-theme-change"));
  }

  system.addEventListener("change", syncTheme);
  window.addEventListener("pageshow", syncTheme);
  syncTheme();
})();

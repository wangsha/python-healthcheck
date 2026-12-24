// Docs7 points other locales at their index. All Latest guides share a slug.
(() => {
  const menu = "#localization-select-content";

  function updateLinks() {
    const links = document.querySelectorAll(`${menu} a[lang]`);
    const locales = new Set(Array.from(links, link => link.lang));
    const parts = location.pathname.split("/").filter(Boolean);
    if (locales.has(parts[0])) parts.shift();
    if (parts.length > 1 || !locales.has("en")) return;

    for (const link of links) {
      const prefix = link.lang === "en" ? [] : [link.lang];
      link.href = "/" + [...prefix, ...parts].join("/") + location.search + location.hash;
    }
  }

  // Recompute on each opening, including after client-side navigation.
  document.addEventListener("click", event => {
    if (event.target.closest("#localization-select-trigger")) updateLinks();
    if (event.target.closest(`${menu} a[lang]`)) {
      // Let the browser follow the updated href instead of the router's cached URL.
      event.stopPropagation();
    }
  }, true);
})();

"""Render the library dashboard and static assets for GitHub Pages."""

import shutil
from pathlib import Path

from healthcheck import HealthCheck, discover_version
from healthcheck.cli import (
    healthy_gateway_check,
    payment_gateway_check,
    postgres_check,
    redis_cache_check,
)
from healthcheck.dashboard import render_html

DOCS7_URL = "https://wangsha-python-healthcheck.docs7.io/"
CONTEXT7_WIDGET = (
    '<script async src="https://context7.com/widget.js"'
    ' data-library="/wangsha/python-healthcheck"></script>'
)


def render(healthy, *, embedded=False):
    def payment_check():
        return healthy_gateway_check() if healthy else payment_gateway_check()

    def tls_expiry_check():
        if healthy:
            return True, {"host": "api.example.com", "days_remaining": 74.0}
        return False, {
            "host": "api.example.com",
            "days_remaining": 11.0,
            "reason": "Certificate expires in 11.0 days (minimum 30 days)",
        }

    health = HealthCheck(
        application=lambda: {
            "PROJECT": "python-healthcheck",
            "STAGE": "demo",
            "VERSION": discover_version(Path.cwd()),
            "service": "Checkout",
            "data_source": "Simulated checks at site build time",
        },
        log_on_failure=False,
    )
    health.add_check(postgres_check, tags=["db"])
    health.add_check(redis_cache_check, tags=["cache"])
    health.add_check(payment_check, tags=["api", "payments"])
    health.add_check(tls_expiry_check, critical=False, tags=["api", "tls"])
    page = render_html(health, health.run_fresh().values())
    target, action = (
        ("./", "Simulate payment outage") if healthy else ("healthy.html", "Restore payments")
    )
    if embedded and healthy:
        target = "dashboard.html"
    back = "" if embedded else f'<a href="{DOCS7_URL}">← Documentation</a>'
    controls = f"""
    <aside class="demo-controls">
      {back}
      <span>Simulated snapshot</span>
      <a class="toggle" href="{target}">{action}</a>
    </aside>
    """
    style = """
    .demo-controls {display:flex;align-items:center;flex-wrap:wrap;gap:12px;
      border-bottom:1px solid var(--edge);padding:16px 0;font-size:13px;color:var(--muted)}
    .demo-controls span {margin-left:auto}
    .demo-controls .toggle {background:var(--ink);color:var(--bg);padding:10px 14px}
    @media(max-width:600px){.demo-controls .toggle {width:100%;justify-content:center}}
    """
    if page.count("<main>") != 1 or page.count("</style>") != 1:
        raise ValueError("Check the dashboard template before injecting demo controls")
    widget = "" if embedded else CONTEXT7_WIDGET
    return (
        page.replace("<main>", "<main>" + controls)
        .replace("</style>", style + "</style>")
        .replace("</body>", widget + "</body>")
    )


def redirect_page(url):
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f'<meta http-equiv="refresh" content="0; url={url}">'
        f'<link rel="canonical" href="{url}"><title>Redirecting…</title></head>'
        f'<body><p>Redirecting to <a href="{url}">{url}</a>.</p></body></html>\n'
    )


if __name__ == "__main__":
    site = Path("site")
    destination = site / "dashboard"
    destination.mkdir(parents=True, exist_ok=True)
    for name, healthy in [("index.html", False), ("healthy.html", True)]:
        (destination / name).write_text(render(healthy), encoding="utf-8")

    embeds = site / "embeds"
    embeds.mkdir(parents=True, exist_ok=True)
    for name, healthy in [("dashboard.html", False), ("healthy.html", True)]:
        (embeds / name).write_text(render(healthy, embedded=True), encoding="utf-8")

    images = site / "images"
    images.mkdir(parents=True, exist_ok=True)
    for asset in Path("docs7/images").glob("*"):
        if asset.is_file():
            shutil.copy2(asset, images / asset.name)

    (site / "index.html").write_text(redirect_page(DOCS7_URL), encoding="utf-8")
    demo = site / "demo"
    demo.mkdir(parents=True, exist_ok=True)
    (demo / "index.html").write_text(redirect_page(DOCS7_URL + "demo"), encoding="utf-8")

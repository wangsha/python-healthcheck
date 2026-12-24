"""Render the library dashboard into two linked GitHub Pages snapshots."""

from pathlib import Path

from healthcheck import HealthCheck, discover_version
from healthcheck.cli import (
    healthy_gateway_check,
    payment_gateway_check,
    postgres_check,
    redis_cache_check,
)
from healthcheck.dashboard import render_html


def render(healthy):
    def payment_check():
        return healthy_gateway_check() if healthy else payment_gateway_check()

    health = HealthCheck(
        application=lambda: {
            "PROJECT": "python-healthcheck",
            "STAGE": "demo",
            "VERSION": discover_version(Path.cwd()),
            "service": "Checkout",
            "data_source": "Simulated checks at site build time",
        },
        checkers=[postgres_check, redis_cache_check, payment_check],
        log_on_failure=False,
    )
    page = render_html(health, health.run_fresh().values())
    target, action = (
        ("./", "Simulate payment outage") if healthy else ("healthy.html", "Restore payments")
    )
    controls = f"""
    <aside class="demo-controls">
      <a href="../">← Documentation</a>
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
    widget = Path("overrides/partials/context7.html").read_text(encoding="utf-8")
    return (
        page.replace("<main>", "<main>" + controls)
        .replace("</style>", style + "</style>")
        .replace("</body>", widget + "</body>")
    )


if __name__ == "__main__":
    destination = Path("site/dashboard")
    destination.mkdir(parents=True, exist_ok=True)
    for name, healthy in [("index.html", False), ("healthy.html", True)]:
        (destination / name).write_text(render(healthy), encoding="utf-8")

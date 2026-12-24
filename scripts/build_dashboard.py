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


def render(healthy, *, embedded=False):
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
    if embedded and healthy:
        target = "dashboard.html"
    back = "" if embedded else '<a href="../">← Documentation</a>'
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
    widget = ""
    if not embedded:
        widget = Path("overrides/partials/context7.html").read_text(encoding="utf-8")
    return (
        page.replace("<main>", "<main>" + controls)
        .replace("</style>", style + "</style>")
        .replace("</body>", widget + "</body>")
    )


def probe_embed():
    """Reuse the interactive portion of the MkDocs guide without its site chrome."""
    source = Path("docs/demo.md").read_text(encoding="utf-8")
    start = source.index('<div class="probe-lab">')
    end = source.index("</script>", start) + len("</script>")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kubernetes probe simulator</title>
<link rel="stylesheet" href="../lab.css">
<style>
:root {{
  color-scheme: light dark;
  --md-default-fg-color--lightest: light-dark(#d7deda, #424b48);
  --md-code-bg-color: light-dark(#eff6f3, #222c29);
  --md-primary-fg-color: #08785f;
  --md-code-font-family: ui-monospace, monospace;
}}
body {{ margin:0; font: 1rem/1.5 system-ui,sans-serif; }}
.probe-lab dl {{ grid-template-columns:repeat(3,minmax(0,1fr)); }}
@media(max-width:440px) {{
  .probe-lab dl {{ grid-template-columns:1fr; gap:.3rem; }}
  .probe-lab dl div {{ display:flex; justify-content:space-between; align-items:center; padding:.4rem; }}
}}
</style>
</head>
<body class="md-typeset"><main>{source[start:end]}</main></body>
</html>
"""


if __name__ == "__main__":
    destination = Path("site/dashboard")
    destination.mkdir(parents=True, exist_ok=True)
    for name, healthy in [("index.html", False), ("healthy.html", True)]:
        (destination / name).write_text(render(healthy), encoding="utf-8")

    embeds = Path("site/embeds")
    embeds.mkdir(parents=True, exist_ok=True)
    (embeds / "probes.html").write_text(probe_embed(), encoding="utf-8")
    for name, healthy in [("dashboard.html", False), ("healthy.html", True)]:
        (embeds / name).write_text(render(healthy, embedded=True), encoding="utf-8")

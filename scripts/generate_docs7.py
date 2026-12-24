"""Generate the Docs7 mirror from the repository's Markdown guides."""

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs"
OUTPUT = ROOT / "docs7"
PAGES = "https://wangsha.github.io/python-healthcheck/"
DESCRIPTIONS = {
    "index": "Run your first dependency check in a Python service or worker.",
    "demo": "Simulate an outage and explore the service dashboard without installing Python.",
    "examples": "Run Flask, FastAPI, Django, worker and Prometheus examples.",
    "best-practices": "Choose failure responses, budget latency and test recovery.",
    "operations": "Configure Kubernetes probes, shared Redis caching, metrics and traces.",
    "api": "Look up runner methods, web adapters, defaults and response contracts.",
    "agents": "Install the coding agent skill and review a generated integration.",
    "maintainers": "Set up the repository, run checks and publish releases.",
}


def embed(title, path, height):
    return (
        f'<iframe title="{title}" src="{PAGES}{path}" width="100%" height="{height}" '
        'loading="lazy" style={{ border: 0, borderRadius: "12px" }}></iframe>'
    )


def convert(slug):
    heading, body = (SOURCE / f"{slug}.md").read_text(encoding="utf-8").split("\n", 1)
    title = heading.removeprefix("# ")
    if slug == "index":
        title = "Getting started"
    if slug == "demo":
        # Docs7 renders MDX. Keep the browser-only JavaScript on GitHub Pages.
        start = body.index('<div class="probe-lab">')
        end = body.index("</script>", start) + len("</script>")
        title = "Interactive demos"
        probe = embed("Kubernetes probe simulator", "embeds/probes.html", 365)
        dashboard = embed("Service health dashboard", "embeds/dashboard.html", 840)
        body = (
            body[:start] + probe + f"\n\n[Open the probe simulator]({PAGES}demo/)" + body[end:]
        )
        body = body.replace(
            "## Run the local dashboard", dashboard + "\n\n## Run the local dashboard"
        )
        body = body.split("![Dashboard showing", 1)[0].rstrip() + "\n"
    if slug == "index":
        body = body.replace(f"]({PAGES}dashboard/)", "](/demo#explore-the-dashboard)")

    lines = [
        "---",
        f"title: {json.dumps(title)}",
        f"description: {json.dumps(DESCRIPTIONS[slug])}",
        "---",
    ]
    fenced = False
    for line in body.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced:
            if "{ .md-button" in line:
                line = "- " + line.split("{ .md-button")[0]
            line = line.replace("](images/", f"]({PAGES}images/")
            line = line.replace("](llms.txt)", f"]({PAGES}llms.txt)")
            line = line.replace("](index.md)", "](/)")
            line = re.sub(r"\]\(([a-z-]+)\.md(?=[)#])", r"](/\1", line)
        lines.append(line)
    if fenced:
        raise ValueError(f"Unclosed code fence in {slug}.md")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if committed MDX is stale")
    args = parser.parse_args()
    config = json.loads((OUTPUT / "docs.json").read_text(encoding="utf-8"))
    pages = [slug for group in config["navigation"]["groups"] for slug in group["pages"]]
    sources = {path.stem for path in SOURCE.glob("*.md")}
    if set(pages) != sources or len(pages) != len(sources) or set(DESCRIPTIONS) != sources:
        raise SystemExit("Align docs7/docs.json and DESCRIPTIONS with docs/*.md")
    stale = []
    for slug in pages:
        path = OUTPUT / f"{slug}.mdx"
        content = convert(slug)
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                stale.append(path.name)
        else:
            path.write_text(content, encoding="utf-8")
    if stale:
        raise SystemExit(f"Run python scripts/generate_docs7.py to update {', '.join(stale)}")
    print(f"{'Verified' if args.check else 'Generated'} {len(pages)} Docs7 pages")


if __name__ == "__main__":
    main()

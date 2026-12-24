"""Generate the Docs7 mirror from the repository's Markdown guides."""

import argparse
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs"
OUTPUT = ROOT / "docs7"
PAGES = "https://wangsha.github.io/python-healthcheck/"
DESCRIPTIONS = {
    "languages": "Find a Chrome Translate language or open the guide in Google Translate.",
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
    if path == "embeds/probes.html":
        # Size against the article column, which narrows when the sidebar opens.
        return (
            '<div style={{ containerType: "inline-size" }}>\n'
            f'  <iframe title="{title}" src="{PAGES}{path}" width="100%" height="{height}" '
            'loading="lazy" style={{ display: "block", border: 0, '
            'height: "clamp(232px, 415px - 30cqw, 326px)" }}></iframe>\n'
            "</div>"
        )
    return (
        f'<iframe title="{title}" src="{PAGES}{path}" width="100%" height="{height}" '
        'loading="lazy" style={{ border: 0, borderRadius: "12px" }}></iframe>'
    )


def convert(slug, tag=None):
    if tag:
        source = subprocess.check_output(
            ["git", "show", f"refs/tags/{tag}:docs/{slug}.md"], cwd=ROOT, text=True
        )
    else:
        source = (SOURCE / f"{slug}.md").read_text(encoding="utf-8")
    heading, body = source.split("\n", 1)
    title = heading.removeprefix("# ")
    if slug == "index":
        title = "Getting started"
    if slug == "demo":
        # Docs7 renders MDX. Keep the browser-only JavaScript on GitHub Pages.
        start = body.index('<div class="probe-lab">')
        end = body.index("</script>", start) + len("</script>")
        title = "Interactive demos"
        probe = embed("Kubernetes probe simulator", "embeds/probes.html", 326)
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

    if tag:
        repo = "https://github.com/wangsha/python-healthcheck"
        body = body.replace("../README.md", f"{repo}/blob/{tag}/README.md")
        body = body.replace(
            "](images/",
            f"](https://raw.githubusercontent.com/wangsha/python-healthcheck/{tag}/docs/images/",
        )
        body = (
            f"\n[Release {tag}]({repo}/releases/tag/{tag}) · [Current documentation](/)\n"
            + body
        )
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
            prefix = f"/{tag}" if tag else ""
            line = line.replace("](index.md)", f"]({prefix or '/'})")
            line = re.sub(r"\]\(([a-z-]+)\.md(?=[)#])", rf"]({prefix}/\1", line)
        lines.append(line)
    if fenced:
        raise ValueError(f"Unclosed code fence in {slug}.md")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if committed MDX is stale")
    parser.add_argument(
        "--archives", action="store_true", help="Read snapshots from local release tags"
    )
    args = parser.parse_args()
    config = json.loads((OUTPUT / "docs.json").read_text(encoding="utf-8"))
    versions = config["navigation"]["versions"]
    current = next(v for v in versions if v.get("default"))
    english = next(item for item in current["languages"] if item["language"] == "en")
    pages = [slug for group in english["groups"] for slug in group["pages"]]
    sources = {path.stem for path in SOURCE.glob("*.md")}
    if set(pages) != sources or len(pages) != len(sources) or set(DESCRIPTIONS) != sources:
        raise SystemExit("Align docs7/docs.json and DESCRIPTIONS with docs/*.md")
    for locale in current["languages"]:
        code = locale["language"]
        if code == "en":
            continue
        localized = [slug for group in locale["groups"] for slug in group["pages"]]
        if localized != [f"{code}/{page}" for page in pages]:
            raise SystemExit(f"Align {code} navigation with the English guides")
        for slug in localized:
            if not (OUTPUT / f"{slug}.mdx").is_file():
                raise SystemExit(f"Missing translated guide {slug}.mdx")
    stale = []
    for version in versions:
        if version is current:
            continue
        tag = "v" + version["version"]
        for group in version["groups"]:
            for page in group["pages"]:
                if not re.fullmatch(
                    r"v[0-9]+[.][0-9]+[.][0-9]+/[a-z-]+", page
                ) or not page.startswith(tag + "/"):
                    raise SystemExit(f"Invalid archive page {page}")
                pages.append(page)
    for page in pages:
        path = OUTPUT / f"{page}.mdx"
        tag, _, slug = page.rpartition("/")
        if tag and not args.archives:
            if not path.is_file():
                raise SystemExit(f"Missing {page}.mdx. Run with --archives")
            continue
        content = convert(slug, tag)
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                stale.append(path.name)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    if stale:
        raise SystemExit(f"Run python scripts/generate_docs7.py to update {', '.join(stale)}")
    print(f"{'Verified' if args.check else 'Generated'} {len(pages)} Docs7 pages")


if __name__ == "__main__":
    main()

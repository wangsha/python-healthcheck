"""Shared web dashboard with a self-contained package template."""

import re
from functools import lru_cache

from jinja2 import Environment, PackageLoader

from . import discover_version, format_results
from .integrations import current_web

_templates = Environment(loader=PackageLoader("healthcheck"), autoescape=True)

_JSON_TOKEN = re.compile(
    r'(?P<key>"(?:[^"\\]|\\.)*")(?=:)'
    r'|(?P<text>"(?:[^"\\]|\\.)*")'
    r"|(?P<number>-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)"
    r"|(?P<literal>true|false|null)"
)


def _check_name(identifier):
    """Keep machine identifiers unchanged outside the HTML label."""
    name = re.sub(r"_(?:status_ok|check|ok)$", "", identifier) or identifier
    words = name.replace("_", " ").strip()
    return words[:1].upper() + words[1:]


_templates.filters["check_name"] = _check_name


_HEADER_FIELDS = {"PROJECT", "VERSION", "hostname", "STAGE", "AWS_REGION"}
_ACRONYMS = {"api", "aws", "cpu", "db", "id", "ip", "os", "sha", "url", "utc"}


def _metadata_rows(application):
    for key, value in application.items():
        if key in _HEADER_FIELDS:
            continue
        words = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(key))
        label = " ".join(
            word.upper() if word.lower() in _ACRONYMS else word.lower()
            for word in re.split(r"[-_\s]+", words)
        ).strip()
        label = label[:1].upper() + label[1:] or str(key)
        text = (
            str(value)
            if isinstance(value, str)
            else current_web().dumps(value, sort_keys=False, indent=2, ensure_ascii=False)
        )
        yield (key, label, text)


def _highlight(data):
    text = current_web().dumps(data, sort_keys=False, indent=4)
    start = 0
    for match in _JSON_TOKEN.finditer(text):
        yield None, text[start : match.start()]
        start = match.end()
        value = match.group()
        kind = match.lastgroup
        if kind != "key":
            if value in ('"failure"', "false"):
                kind = "failure"
            elif value == '"degraded"':
                kind = "degraded"
            elif value in ('"success"', "true"):
                kind = "success"
        yield kind, value
    yield None, text[start:]


@lru_cache(maxsize=32)
def _version(root, source):
    if source is not None:
        return discover_version(source)
    if (root / "__init__.py").is_file():
        return discover_version(root.parent) or discover_version(root)
    return discover_version(root)


def wants_html():
    """Compatibility helper for existing Flask routes."""
    from flask import has_request_context, request

    return (
        has_request_context()
        and request.accept_mimetypes.best_match(["application/json", "text/html"])
        == "text/html"
    )


def snapshot(healthcheck, results):
    data = format_results(results)
    checks = data.pop("results")
    metadata = (
        healthcheck.application()
        if healthcheck.application
        else {"PROJECT": current_web().project}
    )
    if not metadata.get("VERSION"):
        release = _version(current_web().root, healthcheck.version_source)
        if release:
            metadata = {**metadata, "VERSION": release}
    data["application"] = metadata
    data["results"] = checks
    return data


def _grouped_results(healthcheck, results):
    options = getattr(healthcheck, "_options", {})

    def group_of(item):
        opt = options.get(item["checker"])
        return opt.group if opt is not None else None

    if not any(group_of(item) for item in results):
        return [{"name": None, "checks": results}]
    buckets = {}
    for item in results:
        name = group_of(item) or "Other"
        buckets.setdefault(name, []).append(item)
    return [
        {
            "name": name,
            "checks": checks,
            "passed": sum(1 for i in checks if i["passed"]),
            "degraded": sum(1 for i in checks if i.get("degraded")),
            "failed": sum(1 for i in checks if not i["passed"] and not i.get("degraded")),
        }
        for name, checks in buckets.items()
    ]


def render_html(healthcheck, results):
    data = snapshot(healthcheck, results)
    tags = sorted({tag for item in data["results"] for tag in item.get("tags", ())})
    return _templates.get_template("dashboard.html").render(
        data=data,
        protected=healthcheck.details_protected,
        unlocked=healthcheck.details_authorized,
        project=data["application"].get("PROJECT") or current_web().project,
        refresh_url=current_web().path,
        metadata=list(_metadata_rows(data["application"])),
        highlighted_json=_highlight(data),
        nonce=healthcheck.nonce() if healthcheck.nonce else None,
        longest=max((item["duration_ms"] or 0 for item in data["results"]), default=0),
        tags=tags,
        groups=_grouped_results(healthcheck, data["results"]),
    )


def enable_dashboard(healthcheck, *, application=None, nonce=None, version_source=None):
    """Compatibility for apps that explicitly installed the dashboard handlers."""
    healthcheck.application = application
    healthcheck.nonce = nonce
    healthcheck.version_source = version_source
    healthcheck.success_handler = healthcheck.failed_handler = healthcheck.json_response
    healthcheck.success_headers = healthcheck.failed_headers = {
        "Content-Type": "application/json"
    }

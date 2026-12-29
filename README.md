<h1 align="center">python-healthcheck</h1>

<p align="center"><strong>Python health checks for scripts, Flask, FastAPI and Django.</strong></p>

<p align="center">
  <a href="https://pypi.org/project/python-healthcheck/"><img alt="PyPI version" src="https://img.shields.io/pypi/v/python-healthcheck"></a>
  <a href="https://pypistats.org/packages/python-healthcheck"><img alt="PyPI monthly downloads" src="https://img.shields.io/pypi/dm/python-healthcheck"></a>
  <a href="https://pepy.tech/projects/python-healthcheck"><img alt="PyPI total downloads" src="https://static.pepy.tech/badge/python-healthcheck"></a>
  <img alt="Python 3.10+" src="https://img.shields.io/badge/Python-3.10%2B-3776AB">
  <img alt="Async support" src="https://img.shields.io/badge/async-supported-00796B">
  <img alt="IETF health+json" src="https://img.shields.io/badge/IETF-health%2Bjson-00695C">
  <a href="https://context7.com/wangsha/python-healthcheck"><img alt="Context7 docs" src="https://img.shields.io/badge/Context7-docs-00875A"></a>
  <a href="https://app.codecov.io/gh/wangsha/python-healthcheck"><img alt="Codecov coverage" src="https://codecov.io/gh/wangsha/python-healthcheck/branch/main/graph/badge.svg"></a>
  <a href="https://sonarcloud.io/dashboard?id=wangsha_python-healthcheck"><img alt="SonarQube Quality Gate" src="https://sonarcloud.io/api/project_badges/measure?project=wangsha_python-healthcheck&amp;metric=alert_status"></a>
  <a href="https://github.com/wangsha/python-healthcheck/actions/workflows/fossa.yml"><img alt="FOSSA license scan" src="https://img.shields.io/github/actions/workflow/status/wangsha/python-healthcheck/fossa.yml?branch=main&amp;label=FOSSA"></a>
  <a href="https://github.com/wangsha/python-healthcheck/blob/main/LICENSE.txt"><img alt="License MIT" src="https://img.shields.io/badge/license-MIT-brightgreen.svg"></a>
</p>

<p align="center">
  <a href="#features">Features</a> ·
  <a href="#security">Security</a> ·
  <a href="https://wangsha-python-healthcheck.docs7.io/demo#explore-the-dashboard">Live demo</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#dashboard">Dashboard</a> ·
  <a href="#json-api">JSON API</a> ·
  <a href="#resilience-options">Resilience</a> ·
  <a href="#documentation">Documentation</a>
</p>

Register each dependency as a Python function. Run checks in a script or
scheduled job, or expose them over HTTP. The same endpoint serves JSON to
monitors and a self-contained dashboard to browsers.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/wangsha/python-healthcheck/main/docs7/images/dashboard-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/wangsha/python-healthcheck/main/docs7/images/dashboard-light.png">
  <img src="https://raw.githubusercontent.com/wangsha/python-healthcheck/main/docs7/images/dashboard-light.png" alt="Service health dashboard showing a failing dependency group, a domain audit with an expiring certificate, and a passing host audit." width="100%">
</picture>

## Features

- **Zero-dependency standalone runner** — runs checks with `CheckRunner` using only the Python standard library on Python 3.11+ (single `tomli` dependency on Python 3.10) → [Quick start](#quick-start) · [API reference](https://wangsha-python-healthcheck.docs7.io/api#standalone-runner)
- **Native async & mixed checks** — awaits `async def` checks and runs sync checks in worker threads via `run_async()`, `run_fresh_async()`, and FastAPI → [Async checks](#async-checks)
- **Built-in dashboard, JSON & IETF `health+json`** — one endpoint serves JSON, standard IETF `application/health+json`, and a light/dark HTML dashboard with zero external JS or CSS → [Dashboard](#dashboard) · [JSON API](#json-api)
- **Built-in stdlib checks & continuous domain audit** — HTTP/API keyword & latency monitors, TLS version/cipher/HTTP2 ALPN, OWASP security headers, HTTP→HTTPS redirect, CORS, `security.txt`, domain expiry, TCP, UDP, DNS, SMTP, disk, memory, event loop lag, heartbeats, and one-line `audit_domain("example.com")` / `uvx python-healthcheck audit example.com` → [Built-in checks](#built-in-checks)
- **Security-first design** — minimal dependency surface, password-protected output redaction, cache isolation, HTML autoescaping, and CSP nonces → [Security](#security)
- **Optional web adapters** — drop-in support for Flask, FastAPI (async), and Django with optional host/subdomain routing → [Framework examples](https://wangsha-python-healthcheck.docs7.io/examples)
- **Resilience & alerting hooks** — per-check timeouts, optional parallel execution, non-critical `degraded` checks, consecutive-failure thresholds, check tags, and `on_status_change` callbacks → [Resilience options](#resilience-options)
- **Kubernetes probes** — uncached, status-only `/livez`, `/readyz`, and `/startupz` routes (`200 ok` / `503 failed`) → [Kubernetes probes](https://wangsha-python-healthcheck.docs7.io/operations#kubernetes-probes)
- **Caching & shared Redis** — configurable pass/fail TTLs, `cache=False`, and fail-open Redis caching across workers → [Shared Redis cache](https://wangsha-python-healthcheck.docs7.io/operations#shared-redis-cache)
- **Prometheus & OpenTelemetry** — execution metrics and timed spans without sending check outputs or secrets → [Metrics and traces](https://wangsha-python-healthcheck.docs7.io/operations#metrics-and-traces)
- **Coding agent skill** — installable skill guiding framework setup, probe design, and outage tests → [Coding agents](#coding-agents)

## Security

`python-healthcheck` is designed to keep your attack surface small and prevent accidental diagnostic leaks:

- **Minimal Python dependencies:** The standalone core has **0 runtime dependencies** on Python 3.11+ and a single dependency (`tomli`) on Python 3.10 for static TOML version discovery. Framework, Redis, and telemetry integrations are optional extras imported lazily only when used.
- **0 external JS/CSS libraries:** The built-in dashboard ships as one self-contained template with **no external JavaScript libraries, CSS frameworks, web fonts, or CDN calls**—safe for air-gapped environments and strict Content Security Policies.
- **XSS & CSP protection:** Jinja2 HTML autoescaping is always enabled, and a per-request `nonce` callback secures the inline `<style>` and `<script>` blocks. No check output or password is ever written to `localStorage`.
- **Safe static version discovery:** `discover_version()` reads literal version strings via static AST parsing and never executes target Python files.
- **Status-only Kubernetes probes:** `/livez`, `/readyz`, and `/startupz` bypass caches and return plain `ok` / `failed` bodies even when HTML is requested.
- **Host/subdomain restriction:** <a name="subdomains"></a>Passing `subdomain="status.example.com"` rejects other hosts with HTTP `404` before any check runs.
- **Continuous supply-chain checks:** CI enforces 100% statement coverage alongside CodeQL, OpenSSF Scorecard, Dependabot, FOSSA runtime license scanning, and PyPI Trusted Publishing.

### Protect check output

Check output is public by default. Pass `details_password` (or set Flask's `HEALTHCHECK_DETAILS_PASSWORD`) to redact check outputs across HTML and JSON while keeping check names, status codes, and timings visible to monitors:

```python
import os

health = HealthCheck(
    app, "/healthcheck", details_password=os.environ["HEALTHCHECK_DETAILS_PASSWORD"]
)
```

| Request | Check output |
| --- | --- |
| Missing or incorrect password | `Password required` |
| Correct HTTP Basic password (`healthcheck:<password>`) | Fresh results for this request only, bypassing shared caches |

Credentials are verified in constant time. Unlocked requests never populate in-memory or Redis caches, and check outputs are never forwarded to Prometheus or OpenTelemetry observers. Use HTTPS outside localhost (`curl -u healthcheck https://service/healthcheck`). See [Keep diagnostics private](https://wangsha-python-healthcheck.docs7.io/best-practices#keep-diagnostics-private).

## Try the demo

[Open the live dashboard](https://wangsha-python-healthcheck.docs7.io/demo#explore-the-dashboard) in your browser—no installation required—or run the simulated local demo with [uv](https://docs.astral.sh/uv/):

```sh
uvx python-healthcheck demo
```

Open `http://127.0.0.1:8080/healthcheck` (failing, HTTP 500) and enter the password printed in the terminal, or open `http://127.0.0.1:8080/healthy` (HTTP 200). Pass `--port 9000` if port 8080 is busy.

## Quick start

### 1. Install

| Use case | Installation |
| --- | --- |
| Standalone scripts and workers | `python -m pip install python-healthcheck` |
| Flask / FastAPI / Django | `python -m pip install "python-healthcheck[flask]"` (or `[fastapi]`, `[django]`) |
| Prometheus / OpenTelemetry / Redis | `python -m pip install "python-healthcheck[prometheus,opentelemetry,redis]"` |
| All runtime integrations | `python -m pip install "python-healthcheck[all]"` |

### 2. Write and run a check

Each check returns `(passed: bool, output)` where `output` is JSON-serializable. Function names serve as cache and metric keys.

```python
import json
from shutil import disk_usage

from healthcheck import CheckRunner


def disk_space_check():
    disk = disk_usage(".")
    free_pct = 100 * disk.free / disk.total
    return free_pct >= 10, {"free_percent": round(free_pct, 1)}


runner = CheckRunner(checkers=[disk_space_check])
report = runner.run()  # or: await runner.run_async()
print(json.dumps(report, indent=2))
raise SystemExit(1 if report["failed_checks"] else 0)
```

To expose `/healthcheck` over HTTP, see the [Flask](https://wangsha-python-healthcheck.docs7.io/examples#flask), [FastAPI](https://wangsha-python-healthcheck.docs7.io/examples#fastapi), and [Django](https://wangsha-python-healthcheck.docs7.io/examples#django) guides.

## Async checks

Register `async def` checks alongside synchronous checks and call `await runner.run_async()` (or `await runner.run_fresh_async()` to bypass caching). Coroutines are awaited directly on the event loop while synchronous checks run in worker threads so they don't block it:

```python
import asyncio

from healthcheck import CheckRunner


async def event_loop_check():
    loop = asyncio.get_running_loop()
    start = loop.time()
    await asyncio.sleep(0)
    delay_ms = round((loop.time() - start) * 1000, 2)
    return delay_ms < 500, {"delay_ms": delay_ms}


runner = CheckRunner(
    checkers=[disk_space_check, event_loop_check],
    timeout=2.0,
    parallel=True,
)
report = asyncio.run(runner.run_async())
```

FastAPI routes (`HealthCheck(app, "/healthcheck")` and `KubernetesProbes`) use the async runner automatically. Flask and Django routes use the synchronous runner.

## Dashboard

Browsers preferring `text/html` receive the built-in dashboard automatically:

| When you want to… | Use |
| --- | --- |
| Find a failing dependency | Critical failures appear first, followed by degraded non-critical checks. Filter by **Failed**, **Degraded**, **Passed**, or **All**. |
| Investigate a slow check | Compare duration bars and expand a row to inspect its output. |
| Identify a deployment | Display version, host, stage, region, and custom `application` metadata. |
| Compare with a monitor | Expand **Raw JSON** to inspect the exact snapshot. |

The dashboard follows the browser's color scheme and time zone by default (with light/dark and local/UTC toggles) and falls back cleanly to UTC without JavaScript.

## JSON API

JSON clients, `*/*`, and requests without an `Accept` header receive JSON (`200` when passing or degraded by default, `500` when any critical check fails):

```json
{
  "status": "failure",
  "timestamp": "2026-12-24T07:30:00Z",
  "summary": {
    "total": 1,
    "passed": 0,
    "failed": 1,
    "total_duration_ms": 0.42
  },
  "failed_checks": ["disk_space_check"],
  "results": [
    {
      "checker": "disk_space_check",
      "output": {"free_percent": 7.2},
      "passed": false,
      "duration_ms": 0.42,
      "checked_at": "2026-12-24T07:30:00Z",
      "expires_in_seconds": 9
    }
  ],
  "hostname": "orders-01"
}
```

### IETF `application/health+json`

Send `Accept: application/health+json` to receive the standard [IETF Health Check Response Format](https://inadarei.github.io/rfc-healthcheck/) (`status`: `"pass"`, `"warn"`, or `"fail"`), with `version`, `serviceId`, and per-check observations:

```sh
curl -H 'Accept: application/health+json' http://127.0.0.1:8000/healthcheck
```

```json
{
  "status": "warn",
  "version": "1.5.0",
  "serviceId": "orders",
  "checks": {
    "optional_cache": [
      {
        "status": "warn",
        "time": "2026-12-24T07:30:00Z",
        "observedValue": 1.24,
        "observedUnit": "ms",
        "output": "cache unavailable"
      }
    ]
  }
}
```

## Built-in checks

`healthcheck.checks` provides stdlib-only check factories (**0 extra dependencies**) for HTTP/JSON APIs, keywords (exists & absent), slow-response SLAs, TLS version/cipher/HTTP2 ALPN, OWASP security headers, HTTP→HTTPS redirects, CORS, `security.txt`, domain expiry, TCP, UDP, DNS, SMTP, disk space, RSS memory, event loop lag, and heartbeats:

```python
from healthcheck.checks import audit_domain, heartbeat_check, http_check

# One-line continuous production & security audit (8 tagged checks: DNS, HTTPS,
# TLS/cipher, HTTP->HTTPS redirect, security headers, CORS, security.txt, RDAP)
audit_domain("example.com", runner=health)

# Or compose individual checks
health.add_check(
    http_check(
        "https://api.example.com/status",
        keyword="operational",
        keyword_absent="Maintenance",
        max_latency_ms=500,
        timeout=3.0,
    )
)
hb = heartbeat_check(max_age_seconds=60, name="sync_worker")
health.add_check(hb)
```

Load bulk checks declaratively from `.toml` or `.json` (`health.load_checks("checks.toml")`) or run one-shot checks and audits directly from the CLI (exits `0` on pass, `1` on failure):

```sh
uvx python-healthcheck audit example.com
uvx python-healthcheck audit example.com --strict
uvx python-healthcheck check https://api.example.com/status --keyword operational --tls-days 14
uvx python-healthcheck check --config checks.toml
```

## Resilience options

Configure timeouts, concurrency, non-critical checks, and flap dampening on `CheckRunner`, `HealthCheck`, `KubernetesProbes`, or individual checks:

```python
health = HealthCheck(
    app,
    "/healthcheck",
    timeout=2.0,  # Per-check timeout in seconds (default 30)
    parallel=True,  # Run uncached checks concurrently
    max_workers=4,  # Thread pool cap for parallel sync runs
    failure_threshold=2,  # Consecutive failures before flipping to failed
    degraded_status=200,  # HTTP status when only non-critical checks fail
)
health.add_check(database_check, timeout=1.0, failure_threshold=1)
health.add_check(optional_cache_check, critical=False)
```

- **Timeouts:** Checks time out after 30 seconds by default. Pass `timeout=None` to disable this, or when sync checks rely on connections tied to the calling thread, such as SQLite or Django database connections. Exceeding `timeout` fails the check with a message such as "Check timed out after 2s" (custom exception handlers still receive `TimeoutError`) without blocking the runner (non-blocking worker thread shutdown for sync, `asyncio.wait_for` for async).
- **Parallel execution:** `parallel=True` runs uncached checks concurrently (`ThreadPoolExecutor` for sync, `asyncio.gather` for async) while keeping deterministic registration and failure-first ordering.
- **Degraded checks:** Non-critical failures (`critical=False`) report `status: "degraded"` with `degraded_checks` and `summary.degraded`, return `degraded_status` (default `success_status`), and keep Kubernetes probes healthy.
- **Failure thresholds:** `failure_threshold > 1` absorbs transient failures below the threshold (re-checking on `failed_ttl`) and resets immediately on recovery.

## Documentation

Full guides, runnable examples, and operational references live on [Docs7](https://wangsha-python-healthcheck.docs7.io/):

| Topic | Documentation |
| --- | --- |
| **Getting started** | [First check & installation](https://wangsha-python-healthcheck.docs7.io/) |
| **Web integrations** | [Flask](https://wangsha-python-healthcheck.docs7.io/examples#flask) · [FastAPI](https://wangsha-python-healthcheck.docs7.io/examples#fastapi) · [Django](https://wangsha-python-healthcheck.docs7.io/examples#django) · [Subdomains](https://wangsha-python-healthcheck.docs7.io/api#web-adapters) |
| **Operations** | [Kubernetes probes](https://wangsha-python-healthcheck.docs7.io/operations#kubernetes-probes) · [Shared Redis cache](https://wangsha-python-healthcheck.docs7.io/operations#shared-redis-cache) · [Prometheus & OpenTelemetry](https://wangsha-python-healthcheck.docs7.io/operations#metrics-and-traces) |
| **Production best practices** | [Failure budgets, caching, secrets & recovery tests](https://wangsha-python-healthcheck.docs7.io/best-practices) |
| **API reference** | [CheckRunner, HealthCheck, Caching, Scheduled runs & EnvironmentDump](https://wangsha-python-healthcheck.docs7.io/api) <a name="environment-diagnostics"></a> |
| **Interactive demos** | [Live dashboard & Kubernetes probe simulator](https://wangsha-python-healthcheck.docs7.io/demo) |
| **Development & releases** | [Local checks, 100% coverage & maintainer guide](https://wangsha-python-healthcheck.docs7.io/maintainers) <a name="development"></a> |
| **LLM reference** | [llms.txt](https://wangsha-python-healthcheck.docs7.io/llms.txt) |

## Coding agents

Install the [python-healthcheck skill](https://wangsha-python-healthcheck.docs7.io/agents) in a service repository to guide your coding agent through framework integration, probe design, and outage tests:

```sh
npx skills add wangsha/python-healthcheck --skill python-healthcheck
```

## Credits

<a name="maintenance-wangsha"></a>

Frank Stratton created the original Healthcheck library at Runscope.
[Sha (@wangsha)](https://github.com/wangsha) maintains this independent
continuation. Thank you to Frank and everyone who contributed to the original project.

## Contributors

- [Frank Stratton (@frankstratton)](https://github.com/frankstratton) — original author, code, documentation
- [Sha (@wangsha)](https://github.com/wangsha) — maintainer, code, documentation, tests

## License

Released under the [MIT license](https://github.com/wangsha/python-healthcheck/blob/main/LICENSE.txt).

[FOSSA checks runtime dependencies](https://github.com/wangsha/python-healthcheck/actions/workflows/fossa.yml)
on every push to `main`. The scan includes all optional integrations and excludes
development, testing, linting and tooling dependencies.

[![FOSSA runtime license report](https://app.fossa.com/api/projects/custom%2B14541%2Fgithub.com%2Fwangsha%2Fpython-healthcheck.svg?type=large)](https://app.fossa.com/projects/custom%2B14541%2Fgithub.com%2Fwangsha%2Fpython-healthcheck?ref=badge_large)

Copyright © 2026–present Sha and python-healthcheck contributors.

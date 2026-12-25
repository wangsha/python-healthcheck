---
name: python-healthcheck
description: Add, troubleshoot or review Python service health checks with python-healthcheck, including Flask, FastAPI, Django, worker checks, Kubernetes probes, caching and telemetry. Use when implementing service health endpoints or probe tests. Excludes repository health scores and medical checks.
---

# Python service health checks

1. Inspect the target's dependency file, app factory or URL configuration,
   existing health endpoints, ingress policy and deployment probes. Preserve
   existing response contracts. If a different library already meets the
   request, avoid migrating it without agreement.
2. Determine which failures should stop traffic. Separate optional degradation
   from readiness. Leave shared databases and network services out of liveness.
3. Add only the required extras using the project's package manager. Install
   `python-healthcheck`, import `healthcheck`. The legacy distribution
   `healthcheck` shares the import path. Resolve a collision before proceeding.
4. Write uniquely named zero-argument checks returning a boolean and
   JSON-serializable output. Reuse the application's clients and connection
   pools. Bound each operation with driver timeouts, including pool acquisition.
   Read [dependency patterns](references/dependencies.md) for SQL and Redis.
5. Use the closest runnable example below. Replace simulated state with the
   actual dependency and keep test-only failure controls out of production.
   Attach routes once at application startup. Keep diagnostics internal.
6. Verify success, timeout, failure and recovery with fakes or test clients.
   Confirm exact paths, response codes, body redaction and cache behavior.
   Report changes, the tests actually run and unresolved deployment assumptions.

## Select a pattern

- [Worker](examples/worker.py) uses CheckRunner. Use [Async worker](examples/async_worker.py)
  and `await runner.run_async()` for mixed sync/async checks. Derive process exit codes from the snapshot.
- [Declarative checks](examples/checks.toml) loads stdlib checks from `.toml` or `.json`
  via `health.load_checks(path)` or `python-healthcheck check --config checks.toml`.
- [Flask](examples/flask_service.py) uses the flask extra. For factories call
  `health.init_app(app, "/healthcheck")` once per app.
- [FastAPI](examples/fastapi_service.py) uses the fastapi extra. Keep blocking
  drivers in synchronous checks so the async runner can offload them.
- [Django](examples/django_service.py) uses the django extra. Copy the URL
  patterns into the existing URLconf. Keep the project's own settings.
- [Probes and telemetry](references/operations.md) explains timeouts, concurrency,
  degraded checks, thresholds, routing and metric labels. [Runnable metrics example](examples/metrics.py).

## Built-in checks & resilience

Use `healthcheck.checks` (stdlib-only, zero extra deps) instead of hand-rolling
common monitors: `http_check` (status, `keyword`, `keyword_absent`, `json_body`,
`response_headers`, `json_checks`, `expected_http_version`, `max_latency_ms`),
`tls_certificate_check` (expiry, `min_tls_version`, `min_cipher_bits`, `require_alpn`),
`security_headers_check`, `https_redirect_check`, `cors_check`, `security_txt_check`,
`audit_domain`, `tcp_check`, `udp_check`, `dns_check`, `domain_expiry_check`,
`smtp_check`, `disk_space_check`, `memory_check`, `event_loop_lag_check`,
`heartbeat_check`, `file_freshness_check`, `load_checks`, and `import_cloudflare_zones`.

Configure `timeout`, `parallel=True`, `failure_threshold`, `tags`, and
`on_status_change` on `CheckRunner`/`HealthCheck` or `add_check`/`add_checks`.
Mark non-critical dependencies with `critical=False` so failures report
`"status": "degraded"` (and `200` / `degraded_status`) without failing probes.

The diagnostic endpoint returns 500 on critical failure by default. Set
`failed_status=503` if that matches the service contract. KubernetesProbes
returns 503 on critical failure regardless of dashboard settings. Check access with
`Accept: application/json`, `Accept: application/health+json` (IETF format), and
`Accept: text/html`. With `details_password` configured, names, timings and metadata
remain visible. Keep credentials, connection strings and raw exception messages out
of all returned values.

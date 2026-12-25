# Healthcheck Changelog

## [2.0.0](https://github.com/wangsha/python-healthcheck/compare/v1.5.0...v2.0.0) (2026-12-25)


### ⚠ BREAKING CHANGES

* CheckRunner, HealthCheck and KubernetesProbes default to timeout=30.0 instead of None, so sync checks run in a worker thread. Pass timeout=None to restore the previous behavior, for example when checks share a SQLite connection or reuse Django database connections.

### Features

* add built-in stdlib checks, TOML/JSON loader, IETF health+json, tags, hooks, and dashboard UI updates ([#13](https://github.com/wangsha/python-healthcheck/issues/13)) ([6561201](https://github.com/wangsha/python-healthcheck/commit/656120107114ef2bbab3f5f4943b302a3c307c86))

## [1.5.0](https://github.com/wangsha/python-healthcheck/compare/v1.4.5...v1.5.0) (2026-12-24)


### Features

* add timeouts, parallel execution, degraded checks, and failure thresholds ([#9](https://github.com/wangsha/python-healthcheck/issues/9)) ([f14f743](https://github.com/wangsha/python-healthcheck/commit/f14f743eba5d309ffe156e4960cddd2125798fa1))

## [1.4.5](https://github.com/wangsha/python-healthcheck/compare/v1.4.4...v1.4.5) (2026-12-24)

### Dashboard and packaging

* The health dashboard now uses system fonts for labels and monospaced output.
* PyPI now links to the [Docs7 guides](https://wangsha-python-healthcheck.docs7.io/) from both Homepage and Documentation.
* Source builds now support `uv_build>=0.12.0,<0.15`. Runtime dependencies and the Python API are unchanged.

### Documentation

* Browse the current guides in ten languages and access archived guides for v1.4.0 through v1.4.4. Switching languages keeps the current guide open.
* [Simulate a database or cache outage](https://wangsha-python-healthcheck.docs7.io/demo) to compare liveness, readiness and diagnostic responses. The embedded dashboard shows failure and recovery snapshots.
* The docs follow system appearance on page load and Safari page restore while respecting manual theme choices.
* Use the [coding agent guide](https://wangsha-python-healthcheck.docs7.io/agents) and runnable examples to add health checks to an existing service.

## [1.4.4](https://github.com/wangsha/python-healthcheck/compare/v1.4.3...v1.4.4) (2026-12-24)


### Bug Fixes

* enforce read-only methods and same-origin browser requests in the Flask demo ([cfe1f75](https://github.com/wangsha/python-healthcheck/commit/cfe1f75507bee2a0134c7e50e4fc966db3aaccc5))
* harden demo, dashboard and CI workflows and add SonarQube quality gate badge ([e8c405c](https://github.com/wangsha/python-healthcheck/commit/e8c405c1defb20b13543e8e49421cc10b59c0e5a))

## [1.4.3](https://github.com/wangsha/python-healthcheck/compare/v1.4.2...v1.4.3) (2026-12-24)


### Bug Fixes

* replace the pending FOSSA notice on PyPI with live runtime license badges ([6478609](https://github.com/wangsha/python-healthcheck/commit/64786093ca7ff6b39381f58d67087d4347ed03ba))

## [1.4.2](https://github.com/wangsha/python-healthcheck/compare/v1.4.1...v1.4.2) (2026-12-24)


### Bug Fixes

* load dashboard screenshots on PyPI using absolute URLs ([6c73d13](https://github.com/wangsha/python-healthcheck/commit/6c73d13e1e5ba58917ab4dd88ef1cb9886f1bfe5))

## [1.4.1](https://github.com/wangsha/python-healthcheck/compare/v1.4.0...v1.4.1) (2026-12-24)


### Documentation

* show PyPI installation and demo commands ([11dbe64](https://github.com/wangsha/python-healthcheck/commit/11dbe646174dc58b0e98d3e113acb0dff3b6171b))

### 1.4.0

- Launch the local dashboard with `uvx python-healthcheck demo` or `uv run demo.py`.
- Keep Werkzeug in the Flask extra only and separate test, lint and hook dependencies.
- Add optional Redis, Prometheus and OpenTelemetry integrations and Kubernetes probes.
- Add Markdown documentation, dependency updates, security scans and automated releases.

- Allow disabling result caching and restricting the dashboard and API to a subdomain.
- Run checks without a web framework using `CheckRunner`.
- Install Flask, FastAPI and Django integrations as optional extras.
- Support mixed sync and async checks in FastAPI and the standalone async runner.
- Publish as `python-healthcheck` while keeping the `healthcheck` import.
- Add the HTML dashboard, application metadata, version discovery and check timings.
- Support optional password protection and trusted server-side diagnostics.

- Build the library and bundled dashboard with uv and PEP 621 metadata.
- Test installed packages on Python 3.10 through 3.15.
- Restore environment diagnostics without pip and mask secret and credential keys.
- Keep each request's external cache local while checks are running.

### 1.3.1
- Fix for 'Inappropriate ioctl for device' error on posix systems.

### 1.3.0
- Adds support for init_app construction of healthcheck objects. Thanks to
  Iuri de Silvio for the pull request.


### 1.2.0
- Adds support for Python 3.x. Thanks to Guilherme D'Amoreira for the pull
request.

### 1.1.0
- Added the `EnvironmentDump` class which provides a second endpoint for
details about your application's environment.

### 1.0.0
- Incremented the version number to indicate that this is a stable release.

### 0.2
- Added caching to health check responses. Successful checks are cached for 27
seconds; failures are cached for 9 seconds.
- Removed the "simple" view of the health check, which had been available with
the query string `?simple=true`. This isn't necessary now that we cache the
results of the checks.
- Added `timestamp` field to the outer level of the JSON response, and
`timestamp` and `expires` to each check result.

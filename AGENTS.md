# Working on python-healthcheck

The distribution is `python-healthcheck`. The import is `healthcheck`.
For adding checks to a consumer service, follow [the installable skill](skills/python-healthcheck/SKILL.md).

## Local verification

Use uv 0.14.x and Python 3.10–3.15. From the repository root run

```sh
uv sync --locked --extra all
uv run --no-sync python -m pytest --cov --cov-report=term-missing
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
```

CI requires 100% statement coverage. For packaging changes, repeat the installed
package test in [the README](README.md#development). For documentation
changes, build the site and run the example checks described there.

## Boundaries to preserve

- Keep the standalone runner usable without a web framework. Import optional
  integrations lazily. Exercise FastAPI and Django without Flask or Werkzeug.
- Keep sync and async result schemas aligned. Check names are cache and metric
  keys. Preserve registration order during execution and failure-first reports.
- Test authorization on HTML and JSON. An unlocked request must never populate
  shared caches with diagnostic output. Probe bodies must remain status-only.
- Keep examples deterministic and offline. Test failure and recovery, including
  cached states when changing the runner. Keep template autoescaping enabled.
- Release Please owns version updates. Keep workflow actions pinned to commit
  hashes and restrict write permissions to the job that needs them.

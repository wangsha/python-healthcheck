"""Run each example in its own interpreter, including Django's global settings."""

import json
import subprocess
import sys
from pathlib import Path

EXAMPLES = Path(__file__).resolve().parents[1] / "skills" / "python-healthcheck" / "examples"


def run(*args, expected=0):
    result = subprocess.run(
        [sys.executable, *args], cwd=EXAMPLES, stdout=subprocess.PIPE, text=True, timeout=30
    )
    if result.returncode != expected:
        raise RuntimeError(f"{args[0]} exited with {result.returncode}")
    return result.stdout


clients = {
    "flask": "client = service.app.test_client()",
    "fastapi": "from fastapi.testclient import TestClient\nclient = TestClient(service.app)",
    "django": "import django\ndjango.setup()\nfrom django.test import Client\nclient = Client()",
}

for framework, setup in clients.items():
    run(
        "-c",
        f"import {framework}_service as service\n{setup}\n"
        """
for service.online in (True, False, True):
    assert client.get('/livez').status_code == 200
    ready = client.get('/readyz')
    assert ready.status_code == (200 if service.online else 503)
    assert ready.headers['Cache-Control'] == 'no-store'
    body = ready.data if hasattr(ready, 'data') else ready.content
    assert body == (b'ok' if service.online else b'failed')
    response = client.get('/healthcheck')
    assert response.status_code == (200 if service.online else 500)
    assert 'application/json' in response.headers['Content-Type']
""",
    )
    print(framework, "passed")

assert json.loads(run("worker.py"))["failed_checks"] == []
assert json.loads(run("worker.py", "--offline", expected=1))["failed_checks"] == [
    "database_check"
]
assert json.loads(run("async_worker.py"))["failed_checks"] == []
offline_async = json.loads(run("async_worker.py", "--offline", expected=1))
assert offline_async["failed_checks"] == ["database_check"]
assert offline_async["degraded_checks"] == ["cache_check"]
assert 'healthcheck_up{check="queue_check"} 1.0' in run("metrics.py")
print("worker, async_worker and metrics passed")

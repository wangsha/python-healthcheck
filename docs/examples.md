# Frameworks and executable examples

Choose the extra that matches your application. The default diagnostic route
returns JSON. Request `Accept: text/html` for the dashboard. All examples below
use a simulated database. Replace it with a bounded operation in your service.

## Flask

```sh
python -m pip install "python-healthcheck[flask]"
```

```python
from flask import Flask
from healthcheck import HealthCheck

app = Flask(__name__)


def database_check():
    return True, "available"


HealthCheck(app, "/healthcheck", checkers=[database_check])
```

In an application factory create the check object first and call
`health.init_app(app, "/healthcheck")` during setup.

## FastAPI

```sh
python -m pip install "python-healthcheck[fastapi]" uvicorn
```

```python
from fastapi import FastAPI
from healthcheck import HealthCheck
from healthcheck.probes import KubernetesProbes

app = FastAPI()


async def database_check():
    return True, "available"


HealthCheck(app, "/healthcheck", checkers=[database_check])
KubernetesProbes(liveness=[], readiness=[database_check]).init_app(app)
```

Save as `service.py` and run `uvicorn service:app`. Use the application's
async driver inside the check. Wrap blocking drivers in synchronous checks.

## Django

```sh
python -m pip install "python-healthcheck[django]"
```

Append to an existing URLconf. Keep the project's settings and middleware.

```python
from django.urls import path
from healthcheck import HealthCheck
from healthcheck.probes import KubernetesProbes


def database_check():
    return True, "available"


health = HealthCheck(checkers=[database_check])
urlpatterns.append(path("healthcheck", health.as_django_view()))
urlpatterns.extend(KubernetesProbes(liveness=[], readiness=[database_check]).django_urls())
```

## Run the complete examples

From a [repository checkout](https://github.com/wangsha/python-healthcheck)
with uv installed, run these commands one at a time. Stop a running server
with Ctrl+C before starting another on the same port.

```sh
cd skills/python-healthcheck/examples
uv run --no-project --with python-healthcheck worker.py
uv run --no-project --with python-healthcheck worker.py --offline
uv run --no-project --with 'python-healthcheck[prometheus]' metrics.py
uv run --no-project --with 'python-healthcheck[flask]' flask_service.py
uv run --no-project --with 'python-healthcheck[fastapi]' --with uvicorn uvicorn fastapi_service:app
uv run --no-project --with 'python-healthcheck[django]' django_service.py runserver 127.0.0.1:8000 --noreload
```

The offline worker intentionally exits with code 1. The metrics example
emits Prometheus text. Each web example serves the following requests.

```sh
curl -i http://127.0.0.1:8000/livez
curl -i http://127.0.0.1:8000/readyz
curl -i http://127.0.0.1:8000/healthcheck
```

Change `online = True` to `False` in the chosen example and restart it.
Expect HTTP 200, 503 and 500 respectively. The repository's
[example checks](https://github.com/wangsha/python-healthcheck/blob/main/scripts/check_examples.py)
also exercise recovery in the same process.

"""Run with python flask_service.py."""

from flask import Flask

from healthcheck import HealthCheck
from healthcheck.probes import KubernetesProbes

app = Flask(__name__)
online = True


def database_check():
    return online, "available" if online else "unavailable"


HealthCheck(app, "/healthcheck", checkers=[database_check], cache=False, log_on_failure=False)
KubernetesProbes(liveness=[], readiness=[database_check]).init_app(app)

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000)

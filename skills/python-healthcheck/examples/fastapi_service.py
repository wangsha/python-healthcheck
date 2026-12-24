"""Run with uvicorn fastapi_service:app."""

from fastapi import FastAPI

from healthcheck import HealthCheck
from healthcheck.probes import KubernetesProbes

app = FastAPI()
online = True


async def database_check():
    return online, "available" if online else "unavailable"


HealthCheck(app, "/healthcheck", checkers=[database_check], cache=False, log_on_failure=False)
KubernetesProbes(liveness=[], readiness=[database_check]).init_app(app)

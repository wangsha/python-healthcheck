"""Observe one execution with an isolated Prometheus registry."""

from prometheus_client import CollectorRegistry, generate_latest

from healthcheck import CheckRunner
from healthcheck.telemetry import Prometheus


def queue_check():
    return True, "available"


registry = CollectorRegistry()
runner = CheckRunner(checkers=[queue_check], observers=[Prometheus(registry)])
runner.run()
print(generate_latest(registry).decode())

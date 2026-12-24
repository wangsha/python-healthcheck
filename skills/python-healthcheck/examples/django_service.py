"""Run with python django_service.py runserver 127.0.0.1:8000 --noreload."""

import secrets
import sys

from django.conf import settings
from django.urls import path

from healthcheck import HealthCheck
from healthcheck.probes import KubernetesProbes

settings.configure(
    ROOT_URLCONF=__name__,
    SECRET_KEY=secrets.token_urlsafe(32),
    ALLOWED_HOSTS=["127.0.0.1", "localhost", "testserver"],
)
online = True


def database_check():
    return online, "available" if online else "unavailable"


health = HealthCheck(checkers=[database_check], cache=False, log_on_failure=False)
probes = KubernetesProbes(liveness=[], readiness=[database_check])
urlpatterns = [path("healthcheck", health.as_django_view()), *probes.django_urls()]

if __name__ == "__main__":
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)

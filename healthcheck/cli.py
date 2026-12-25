"""Local dashboard demo and one-shot synthetic check CLI."""

import argparse
import json
import os
import secrets
import shutil
import time
import urllib.parse
from importlib.metadata import version
from importlib.util import find_spec

from . import CheckRunner, HealthCheck
from .checks import (
    audit_domain,
    dns_check,
    http_check,
    load_checks,
    tcp_check,
    tls_certificate_check,
)


def application():
    return {
        "PROJECT": "python-healthcheck",
        "VERSION": version("python-healthcheck"),
        "hostname": "localhost",
        "STAGE": "demo",
    }


def postgres_check():
    time.sleep(0.012)
    return True, "Connection established"


def redis_cache_check():
    time.sleep(0.003)
    return True, "PONG"


def payment_gateway_check():
    time.sleep(0.125)
    return False, "Upstream request timed out"


def healthy_gateway_check():
    time.sleep(0.035)
    return True, "Gateway reachable"


def create_demo(password=None):
    from flask import Flask, abort, redirect, request

    app = Flask(__name__)

    # Keep the entire demo read-only, even if a route later accepts writes.
    @app.before_request
    def protect_demo():
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            abort(405, valid_methods=["GET", "HEAD", "OPTIONS"])
        if request.headers.get("Sec-Fetch-Site") in {"cross-site", "same-site"}:
            abort(403)
        if request.origin is not None and request.origin != request.host_url.rstrip("/"):
            abort(403)

    @app.get("/")
    def index():
        return redirect("/healthcheck")

    HealthCheck(
        app,
        "/healthcheck",
        application=application,
        checkers=[postgres_check, redis_cache_check, payment_gateway_check],
        details_password=password or secrets.token_urlsafe(16),
        log_on_failure=False,
    )
    HealthCheck(
        app,
        "/healthy",
        endpoint="healthy",
        application=application,
        checkers=[postgres_check, redis_cache_check, healthy_gateway_check],
    )
    return app


def _run_cli_check(args, parser):
    runner = CheckRunner(cache=False, parallel=True, log_on_failure=False)
    if args.config:
        load_checks(args.config, runner=runner)
    if args.url:
        runner.add_check(
            http_check(
                args.url,
                expected_status=args.expected_status,
                keyword=args.keyword,
                keyword_absent=args.keyword_absent,
                timeout=args.timeout,
            )
        )
        parsed = urllib.parse.urlsplit(args.url)
        if args.tls_days is not None and parsed.scheme == "https":
            runner.add_check(
                tls_certificate_check(
                    parsed.hostname,
                    parsed.port or 443,
                    min_days_remaining=args.tls_days,
                    timeout=args.timeout,
                )
            )
    if args.tcp:
        host, sep, raw_port = args.tcp.rpartition(":")
        if not sep or not raw_port.isdigit():
            parser.error("--tcp must be in host:port format")
        runner.add_check(tcp_check(host, int(raw_port), timeout=args.timeout))
    if args.dns:
        runner.add_check(dns_check(args.dns))
    if not runner.checkers:
        parser.error("provide a URL, --config, --tcp, or --dns target")

    report = runner.run()
    print(json.dumps(report, indent=2))
    return 1 if report["failed_checks"] else 0


def _run_cli_audit(args):
    runner = CheckRunner(cache=False, parallel=True, log_on_failure=False)
    audit_domain(
        args.domain,
        runner=runner,
        min_tls_days=args.tls_days,
        min_domain_days=args.domain_days,
        timeout=args.timeout,
    )
    report = runner.run()
    print(json.dumps(report, indent=2))
    failed = bool(report["failed_checks"]) or (
        args.strict and bool(report.get("degraded_checks"))
    )
    return 1 if failed else 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python-healthcheck", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="Serve the sample dashboard on localhost")
    demo.add_argument("--port", type=int, default=8080, help="Local port (default 8080)")

    check_cmd = commands.add_parser("check", help="Run one-shot HTTP, TLS, TCP, or DNS checks")
    check_cmd.add_argument("url", nargs="?", help="HTTP(S) URL to check")
    check_cmd.add_argument("--config", help="Path to a TOML or JSON checks config file")
    check_cmd.add_argument(
        "--expected-status", type=int, default=200, help="Expected HTTP status"
    )
    check_cmd.add_argument("--keyword", help="Text that must appear in the HTTP response body")
    check_cmd.add_argument(
        "--keyword-absent", help="Text that must not appear in the HTTP response body"
    )
    check_cmd.add_argument("--timeout", type=float, default=10.0, help="Timeout in seconds")
    check_cmd.add_argument(
        "--tls-days", type=float, help="Minimum TLS certificate days remaining for HTTPS URLs"
    )
    check_cmd.add_argument("--tcp", help="TCP host:port target to check")
    check_cmd.add_argument("--dns", help="Hostname to resolve via DNS")

    audit_cmd = commands.add_parser(
        "audit", help="Run a full production and security audit for a domain"
    )
    audit_cmd.add_argument("domain", help="Domain name to audit (e.g. example.com)")
    audit_cmd.add_argument("--tls-days", type=float, default=14.0, help="Min TLS cert days")
    audit_cmd.add_argument("--domain-days", type=float, default=30.0, help="Min domain days")
    audit_cmd.add_argument("--timeout", type=float, default=5.0, help="Per-check timeout")
    audit_cmd.add_argument(
        "--strict", action="store_true", help="Exit with code 1 on degraded checks too"
    )

    args = parser.parse_args(argv)
    if args.command == "check":
        return _run_cli_check(args, check_cmd)
    if args.command == "audit":
        return _run_cli_audit(args)

    port = args.port
    if not 1 <= port <= 65535:
        demo.error("port must be between 1 and 65535")

    if find_spec("flask") is None:
        # uvx initially installs the base wheel. Reuse the same release with
        # its Flask extra in an isolated tool environment.
        uv = shutil.which("uv")
        if not uv:
            demo.error(
                'Install the demo dependencies with pip install "python-healthcheck[flask]"'
            )
        package = f"python-healthcheck[flask]=={version('python-healthcheck')}"
        return os.execv(
            uv,
            [
                uv,
                "tool",
                "run",
                "--isolated",
                "--from",
                package,
                "python-healthcheck",
                "demo",
                "--port",
                str(port),
            ],
        )

    password = secrets.token_urlsafe(16)
    app = create_demo(password)
    url = f"http://127.0.0.1:{port}"
    print(f"Simulated failure (HTTP 500)  {url}/healthcheck")
    print(f"Demo password                 {password}")
    print(f"All checks passing (HTTP 200) {url}/healthy")
    app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False, load_dotenv=False)

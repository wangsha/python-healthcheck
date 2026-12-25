import asyncio
import inspect
import io
import json
import os
import resource
import shutil
import smtplib
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from healthcheck import CheckRunner
from healthcheck import checks as checks_module
from healthcheck.checks import (
    _NoRedirectHandler,
    audit_domain,
    audit_host,
    cors_check,
    disk_space_check,
    dns_check,
    domain_expiry_check,
    event_loop_lag_check,
    file_freshness_check,
    heartbeat_check,
    http_check,
    https_redirect_check,
    import_cloudflare_zones,
    load_checks,
    memory_check,
    security_headers_check,
    security_txt_check,
    smtp_check,
    tcp_check,
    tls_certificate_check,
    udp_check,
)


class _FakeResponse:
    def __init__(
        self,
        status: int,
        body: bytes,
        headers: dict[str, str] | None = None,
        version: int = 11,
    ):
        self.status = status
        self.headers = headers or {}
        self.version = version
        self._buf = io.BytesIO(body)

    def read(self, n=-1):
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_http_check_validation():
    for bad_url in ("file:///etc/passwd", "ftp://example.com", "http://", "not-a-url"):
        with pytest.raises(ValueError):
            http_check(bad_url)
    for bad_status in (True, [], "200", ["200"], [True]):
        with pytest.raises(ValueError):
            http_check("https://example.com", expected_status=bad_status)
    for bad_kw in ("", 123):
        with pytest.raises(ValueError):
            http_check("https://example.com", keyword=bad_kw)
        with pytest.raises(ValueError):
            http_check("https://example.com", keyword_absent=bad_kw)
    for bad_timeout in (0, -1, True, "5"):
        with pytest.raises(ValueError):
            http_check("https://example.com", timeout=bad_timeout)
        with pytest.raises(ValueError):
            http_check("https://example.com", max_latency_ms=bad_timeout)
    with pytest.raises(ValueError):
        http_check("https://example.com", body="raw", json_body={"a": 1})
    with pytest.raises(ValueError):
        http_check("https://example.com", expected_http_version="2.0")
    for bad_bytes in (0, -10, False, "100"):
        with pytest.raises(ValueError):
            http_check("https://example.com", max_bytes=bad_bytes)
    for bad_name in ("", "   ", 42):
        with pytest.raises(ValueError):
            http_check("https://example.com", name=bad_name)


def test_http_check_status_keywords_api_and_latency(monkeypatch):
    seen_requests = []

    def fake_build_opener(*handlers):
        no_redirect = any(isinstance(h, _NoRedirectHandler) for h in handlers)
        opener = MagicMock()

        def fake_open(req, timeout):
            seen_requests.append(req)
            url = req.full_url
            if url.endswith("/ok"):
                return _FakeResponse(
                    200,
                    b"Service is Operational",
                    {"Content-Type": "text/plain; charset=utf-8"},
                )
            if url.endswith("/api"):
                payload = json.dumps({"status": "ok", "db": {"connected": True}}).encode()
                return _FakeResponse(200, payload, {"Content-Type": "application/json"})
            if url.endswith("/bad-json"):
                return _FakeResponse(200, b"not-json", {"Content-Type": "application/json"})
            if url.endswith("/maintenance"):
                return _FakeResponse(200, b"Service is Operational - Maintenance in progress")
            if url.endswith("/redirect"):
                if no_redirect:
                    raise urllib.error.HTTPError(url, 302, "Found", {}, io.BytesIO(b""))
                return _FakeResponse(200, b"Service is Operational")
            if url.endswith("/auth"):
                if req.get_header("Authorization") == "Bearer secret":
                    return _FakeResponse(200, b"authorized")
                raise urllib.error.HTTPError(
                    url, 401, "Unauthorized", {}, io.BytesIO(b"denied")
                )
            if url.endswith("/not-found"):
                raise urllib.error.HTTPError(
                    url, 404, "Not Found", {}, io.BytesIO(b"missing page")
                )
            if url.endswith("/slow"):
                time.sleep(0.02)
                return _FakeResponse(200, b"slow ok")
            if url.endswith("/timeout"):
                raise TimeoutError("timed out")
            raise urllib.error.HTTPError(url, 500, "Error", {}, io.BytesIO(b"internal error"))

        opener.open.side_effect = fake_open
        return opener

    monkeypatch.setattr(urllib.request, "build_opener", fake_build_opener)

    # Verify _NoRedirectHandler suppresses redirects
    assert _NoRedirectHandler().redirect_request(None, None, 302, "Found", {}, "/ok") is None

    # Basic status check + default name + http_version assertion
    basic = http_check("https://api.example.com/ok", expected_http_version="1.1")
    assert basic.__name__ == "http_api_example_com"
    passed, output = basic()
    assert passed is True
    assert output["status_code"] == 200
    assert output["http_version"] == "1.1"

    passed, output = http_check("https://api.example.com/ok", expected_http_version="1.0")()
    assert passed is False
    assert "Expected HTTP/1.0" in output["reason"]

    # Status mismatch
    failing = http_check("https://api.example.com/error", name="api_error")
    assert failing.__name__ == "api_error"
    passed, output = failing()
    assert passed is False
    assert output["status_code"] == 500
    assert "Unexpected HTTP status 500" in output["reason"]

    # Expected 404 (HTTPError path) + keyword match on error body
    passed, output = http_check(
        "https://api.example.com/not-found", expected_status=404, keyword="missing"
    )()
    assert passed is True
    assert output["status_code"] == 404

    # Keyword exists (case sensitive vs insensitive)
    assert http_check("https://api.example.com/ok", keyword="Operational")()[0] is True
    passed, output = http_check("https://api.example.com/ok", keyword="operational")()
    assert passed is False
    assert "not found" in output["reason"]
    assert (
        http_check("https://api.example.com/ok", keyword="operational", case_sensitive=False)()[
            0
        ]
        is True
    )

    # Keyword absent + combined with keyword exists
    assert (
        http_check(
            "https://api.example.com/ok",
            keyword="Operational",
            keyword_absent="Maintenance",
        )()[0]
        is True
    )
    passed, output = http_check(
        "https://api.example.com/maintenance",
        keyword="Operational",
        keyword_absent="maintenance",
        case_sensitive=False,
    )()
    assert passed is False
    assert "Forbidden keyword" in output["reason"]

    # max_bytes cap truncates body read
    passed, _ = http_check("https://api.example.com/ok", keyword="Operational", max_bytes=7)()
    assert passed is False

    # Redirects: follow vs no-follow
    assert http_check("https://api.example.com/redirect", follow_redirects=True)()[0] is True
    passed, output = http_check(
        "https://api.example.com/redirect", expected_status=302, follow_redirects=False
    )()
    assert passed is True
    assert output["status_code"] == 302

    # Custom headers sent, never leaked in output; custom ssl_context path; raw str body
    passed, output = http_check(
        "https://api.example.com/auth",
        method="POST",
        body="ping",
        expected_status=range(200, 300),
        headers={"Authorization": "Bearer secret"},
        keyword="authorized",
        ssl_context=ssl.create_default_context(),
    )()
    assert passed is True
    assert "secret" not in str(output)
    assert seen_requests[-1].data == b"ping"

    # API monitoring: json_body, response_headers, nested json_checks
    passed, output = http_check(
        "https://api.example.com/api",
        method="POST",
        json_body={"probe": True},
        response_headers={"Content-Type": "application/json"},
        json_checks={"status": "ok", "db.connected": True},
    )()
    assert passed is True
    assert seen_requests[-1].get_header("Content-type") == "application/json"

    # Header assertion failure
    passed, output = http_check(
        "https://api.example.com/api",
        response_headers={"X-Custom": "expected"},
    )()
    assert passed is False
    assert "Header 'X-Custom'" in output["reason"]

    # JSON field mismatch and invalid JSON
    passed, output = http_check(
        "https://api.example.com/api", json_checks={"db.missing": True}
    )()
    assert passed is False
    assert "JSON field 'db.missing'" in output["reason"]

    passed, output = http_check(
        "https://api.example.com/bad-json", json_checks={"status": "ok"}
    )()
    assert passed is False
    assert "Invalid JSON response" in output["reason"]

    # Slow response alert (max_latency_ms)
    passed, output = http_check("https://api.example.com/slow", max_latency_ms=5)()
    assert passed is False
    assert "max 5.0ms" in output["reason"]

    # Timeout failure
    passed, output = http_check("https://api.example.com/timeout", timeout=0.05)()
    assert passed is False
    assert "timed out" in output["error"]


def test_http_check_network_error(monkeypatch):
    def fake_build_opener(*handlers):
        opener = MagicMock()
        opener.open.side_effect = urllib.error.URLError("connection refused")
        return opener

    monkeypatch.setattr(urllib.request, "build_opener", fake_build_opener)
    passed, output = http_check("https://example.com")()
    assert passed is False
    assert "connection refused" in output["error"]


def test_tls_certificate_check_validation():
    for bad_host in ("", "  ", "https://example.com", "example.com:443", "a/b", 123):
        with pytest.raises(ValueError):
            tls_certificate_check(bad_host)
    for bad_port in (0, 65536, True, "443"):
        with pytest.raises(ValueError):
            tls_certificate_check("example.com", port=bad_port)
    for bad_days in (-1, True, "14"):
        with pytest.raises(ValueError):
            tls_certificate_check("example.com", min_days_remaining=bad_days)
    with pytest.raises(ValueError):
        tls_certificate_check("example.com", min_tls_version="1.0")
    with pytest.raises(ValueError):
        tls_certificate_check("example.com", min_cipher_bits=0)
    with pytest.raises(ValueError):
        tls_certificate_check("example.com", require_alpn=" ")
    with pytest.raises(ValueError):
        tls_certificate_check("example.com", timeout=0)
    with pytest.raises(ValueError):
        tls_certificate_check("example.com", name=" ")


def test_tls_certificate_check_expiry_and_errors(monkeypatch):
    future = datetime.now(timezone.utc) + timedelta(days=30)
    cert_date = future.strftime("%b %d %H:%M:%S %Y GMT")

    class FakeTLSSocket:
        def __init__(self, cipher=("TLS_AES_256_GCM_SHA384", "TLSv1.3", 256), alpn="h2"):
            self._cipher = cipher
            self._alpn = alpn

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def getpeercert(self):
            return {"notAfter": cert_date}

        def version(self):
            return "TLSv1.3"

        def cipher(self):
            return self._cipher

        def selected_alpn_protocol(self):
            return self._alpn

    class FakeSocket:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    fake_ctx = MagicMock()
    fake_ctx.wrap_socket.return_value = FakeTLSSocket()
    monkeypatch.setattr(ssl, "create_default_context", lambda: fake_ctx)
    monkeypatch.setattr("socket.create_connection", lambda addr, timeout: FakeSocket())

    ok_check = tls_certificate_check(
        "api.example.com",
        min_days_remaining=14,
        min_tls_version="1.3",
        min_cipher_bits=256,
        require_alpn="h2",
    )
    assert ok_check.__name__ == "tls_api_example_com"
    passed, output = ok_check()
    assert passed is True
    assert 29 <= output["days_remaining"] <= 31
    assert output["expires_at"].endswith("Z")
    assert output["tls_version"] == "TLSv1.3"
    assert output["cipher_bits"] == 256
    assert output["alpn"] == "h2"

    # Weak cipher fails
    fake_ctx.wrap_socket.return_value = FakeTLSSocket(
        cipher=("AES128-GCM-SHA256", "TLSv1.2", 128), alpn="http/1.1"
    )
    passed, output = tls_certificate_check("api.example.com", min_cipher_bits=256)()
    assert passed is False
    assert "below 256 bits" in output["reason"]

    # Missing required ALPN (HTTP/2) fails
    passed, output = tls_certificate_check("api.example.com", require_alpn="h2")()
    assert passed is False
    assert "Expected ALPN 'h2'" in output["reason"]

    fake_ctx.wrap_socket.return_value = FakeTLSSocket()

    warn_check = tls_certificate_check(
        "api.example.com", name="api_tls_warn", min_days_remaining=45
    )
    runner = CheckRunner(cache=False, log_on_failure=False)
    runner.add_check(warn_check, critical=False)
    report = runner.run()
    assert report["status"] == "degraded"
    assert report["degraded_checks"] == ["api_tls_warn"]
    assert "Certificate expires in" in report["results"][0]["output"]["reason"]

    # SSL verification error
    fake_ctx.wrap_socket.side_effect = ssl.SSLCertVerificationError("certificate has expired")
    passed, output = tls_certificate_check("expired.example.com")()
    assert passed is False
    assert "certificate has expired" in output["error"]


def test_tcp_check(monkeypatch):
    class FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fast_connect(addr, timeout):
        return FakeConn()

    monkeypatch.setattr(socket, "create_connection", fast_connect)
    check = tcp_check("db.internal", 5432)
    assert check.__name__ == "tcp_db_internal_5432"
    passed, output = check()
    assert passed is True
    assert output["port"] == 5432

    def slow_connect(addr, timeout):
        time.sleep(0.02)
        return FakeConn()

    monkeypatch.setattr(socket, "create_connection", slow_connect)
    passed, output = tcp_check("db.internal", 5432, max_latency_ms=5)()
    assert passed is False
    assert "max 5.0ms" in output["reason"]

    monkeypatch.setattr(
        socket, "create_connection", MagicMock(side_effect=OSError("connection refused"))
    )
    passed, output = tcp_check("db.internal", 5432)()
    assert passed is False
    assert "connection refused" in output["error"]


def test_udp_check(monkeypatch):
    with pytest.raises(TypeError):
        udp_check("dns.internal", 53, payload="bad")
    with pytest.raises(TypeError):
        udp_check("dns.internal", 53, expected_response="bad")
    with pytest.raises(ValueError):
        udp_check("dns.internal", 53, max_bytes=0)

    fake_sock = MagicMock()
    fake_sock.__enter__.return_value = fake_sock
    fake_sock.recvfrom.return_value = (b"PONG", ("127.0.0.1", 53))
    monkeypatch.setattr(socket, "socket", lambda *args, **kwargs: fake_sock)

    # Fire-and-forget UDP send
    check = udp_check("metrics.internal", 8125, payload=b"ping")
    assert check.__name__ == "udp_metrics_internal_8125"
    assert check()[0] is True

    # Expected response match & mismatch
    assert (
        udp_check("metrics.internal", 8125, payload=b"PING", expected_response=b"PONG")()[0]
        is True
    )
    passed, output = udp_check(
        "metrics.internal", 8125, payload=b"PING", expected_response=b"OTHER"
    )()
    assert passed is False
    assert "Expected UDP response not received" in output["reason"]

    # Timeout / socket error
    fake_sock.recvfrom.side_effect = TimeoutError("udp timeout")
    passed, output = udp_check("metrics.internal", 8125, expect_response=True)()
    assert passed is False
    assert "udp timeout" in output["error"]


def test_dns_check(monkeypatch):
    for bad_expected in ("", "  ", [], [""], 123, b"1.2.3.4"):
        with pytest.raises(ValueError):
            dns_check("api.example.com", expected=bad_expected)

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.2.3.4", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("5.6.7.8", 0)),
        ],
    )
    check = dns_check("api.example.com")
    assert check.__name__ == "dns_api_example_com"
    passed, output = check()
    assert passed is True
    assert output["addresses"] == ["1.2.3.4", "5.6.7.8"]

    assert dns_check("api.example.com", expected="1.2.3.4")()[0] is True
    assert dns_check("api.example.com", expected=["1.2.3.4", "5.6.7.8"])()[0] is True
    passed, output = dns_check("api.example.com", expected=["1.2.3.4", "9.9.9.9"])()
    assert passed is False
    assert "9.9.9.9" in output["reason"]

    monkeypatch.setattr(
        socket, "getaddrinfo", MagicMock(side_effect=socket.gaierror("NXDOMAIN"))
    )
    passed, output = dns_check("missing.example.com")()
    assert passed is False
    assert "NXDOMAIN" in output["error"]


def test_disk_space_check(monkeypatch):
    for bad_pct in (-1, 101, True, "10"):
        with pytest.raises(ValueError):
            disk_space_check(min_free_percent=bad_pct)
    for bad_bytes in (-1, False, "100"):
        with pytest.raises(ValueError):
            disk_space_check(min_free_bytes=bad_bytes)

    usage = shutil._ntuple_diskusage(total=1000, used=800, free=200)
    monkeypatch.setattr(shutil, "disk_usage", lambda p: usage)

    ok_check = disk_space_check("/data", min_free_percent=10.0, min_free_bytes=100)
    assert ok_check.__name__ == "disk_data"
    passed, output = ok_check()
    assert passed is True
    assert output["free_percent"] == 20.0

    passed, output = disk_space_check("/data", min_free_percent=25.0)()
    assert passed is False
    assert "below 25.0%" in output["reason"]

    passed, output = disk_space_check("/data", min_free_percent=10.0, min_free_bytes=500)()
    assert passed is False
    assert "below 500 bytes" in output["reason"]
    assert "/data" in output["recommendation"]

    monkeypatch.setattr(shutil, "disk_usage", MagicMock(side_effect=OSError("no such path")))
    passed, output = disk_space_check("/missing")()
    assert passed is False
    assert "no such path" in output["error"]


def test_event_loop_lag_check(monkeypatch):
    with pytest.raises(ValueError):
        event_loop_lag_check(max_lag_ms=0)

    check = event_loop_lag_check(max_lag_ms=500.0)
    assert check.__name__ == "event_loop_lag"
    runner = CheckRunner(checkers=[check], cache=False)
    report = asyncio.run(runner.run_async())
    assert report["status"] == "success"

    async def exercise_slow():
        loop = asyncio.get_running_loop()
        times = iter([10.0, 10.6])
        with monkeypatch.context() as patch:
            patch.setattr(loop, "time", lambda: next(times, 10.6))
            passed, output = await event_loop_lag_check(max_lag_ms=100.0)()
        assert passed is False
        assert "exceeded 100.0ms" in output["reason"]

    asyncio.run(exercise_slow())


def test_heartbeat_check(monkeypatch):
    with pytest.raises(ValueError):
        heartbeat_check(0)
    with pytest.raises(TypeError):
        heartbeat_check(10, initial_beat="yes")

    now = [100.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])

    hb = heartbeat_check(30, name="sync_worker", initial_beat=False)
    assert hb.__name__ == "sync_worker"
    passed, output = hb()
    assert passed is False
    assert "No heartbeat recorded yet" in output["reason"]

    hb.beat()
    now[0] = 110.0
    passed, output = hb()
    assert passed is True
    assert output["age_seconds"] == 10.0

    now[0] = 145.0
    passed, output = hb()
    assert passed is False
    assert "45.0s ago" in output["reason"]


def test_file_freshness_check(tmp_path):
    with pytest.raises(ValueError):
        file_freshness_check(tmp_path / "hb", max_age_seconds=0)

    hb_file = tmp_path / "worker.heartbeat"
    check = file_freshness_check(hb_file, max_age_seconds=60)
    assert check.__name__ == "file_worker_heartbeat"

    # Missing file fails
    passed, output = check()
    assert passed is False
    assert "error" in output

    # Fresh file passes
    hb_file.write_text("ok")
    passed, output = check()
    assert passed is True
    assert output["age_seconds"] <= 5

    # Stale file fails
    old = time.time() - 120
    os.utime(hb_file, (old, old))
    passed, output = check()
    assert passed is False
    assert "max 60.0s" in output["reason"]


def test_memory_check(monkeypatch):
    with pytest.raises(ValueError):
        memory_check(max_rss_mb=0)

    rss_value = 50 * 1024 * 1024 if sys.platform == "darwin" else 50 * 1024
    monkeypatch.setattr(resource, "getrusage", lambda who: SimpleNamespace(ru_maxrss=rss_value))

    ok_check = memory_check(max_rss_mb=100)
    assert ok_check.__name__ == "memory_rss"
    passed, output = ok_check()
    assert passed is True
    assert output["rss_mb"] == 50.0

    passed, output = memory_check(max_rss_mb=25)()
    assert passed is False
    assert "exceeded 25.0MB" in output["reason"]


def test_domain_expiry_check(monkeypatch):
    with pytest.raises(ValueError):
        domain_expiry_check("example.com", min_days_remaining=-1)
    with pytest.raises(ValueError):
        domain_expiry_check("example.com", rdap_base_url="ftp://rdap.org")

    future = (datetime.now(timezone.utc) + timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
    payload = json.dumps(
        {"events": [{"eventAction": "expiration", "eventDate": future}]}
    ).encode()
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda req, timeout, context: _FakeResponse(200, payload)
    )

    check = domain_expiry_check("example.com", min_days_remaining=30)
    assert check.__name__ == "domain_example_com"
    passed, output = check()
    assert passed is True
    assert 59 <= output["days_remaining"] <= 61

    passed, output = domain_expiry_check("example.com", min_days_remaining=90)()
    assert passed is False
    assert "Domain expires in" in output["reason"]

    # Missing expiration event
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda req, timeout, context: _FakeResponse(200, b"{}")
    )
    passed, output = domain_expiry_check("example.com")()
    assert passed is False
    assert "No expiration event" in output["reason"]

    # Invalid date format
    bad_date = json.dumps(
        {"events": [{"eventAction": "expiration", "eventDate": "not-a-date"}]}
    ).encode()
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda req, timeout, context: _FakeResponse(200, bad_date)
    )
    passed, output = domain_expiry_check("example.com")()
    assert passed is False
    assert "error" in output

    # Network error
    monkeypatch.setattr(
        urllib.request, "urlopen", MagicMock(side_effect=urllib.error.URLError("offline"))
    )
    passed, output = domain_expiry_check("example.com")()
    assert passed is False
    assert "offline" in output["error"]


def test_smtp_check(monkeypatch):
    with pytest.raises(TypeError):
        smtp_check("smtp.example.com", use_tls="yes")

    fake_client = MagicMock()
    fake_client.__enter__.return_value = fake_client
    fake_client.noop.return_value = (250, b"OK")
    monkeypatch.setattr(smtplib, "SMTP", lambda host, port, timeout: fake_client)

    check = smtp_check("smtp.example.com")
    assert check.__name__ == "smtp_smtp_example_com_587"
    passed, output = check()
    assert passed is True
    assert output["smtp_code"] == 250
    fake_client.starttls.assert_called_once()

    fake_client.starttls.reset_mock()
    fake_client.noop.return_value = (421, b"Closing")
    passed, output = smtp_check("smtp.example.com", port=25, use_tls=False)()
    assert passed is False
    assert "Unexpected SMTP NOOP code 421" in output["reason"]
    fake_client.starttls.assert_not_called()

    monkeypatch.setattr(
        smtplib, "SMTP", MagicMock(side_effect=smtplib.SMTPConnectError(421, "down"))
    )
    passed, output = smtp_check("smtp.example.com")()
    assert passed is False
    assert "error" in output


def test_load_checks_toml_json_and_add_checks(tmp_path):
    # Load the repository's complete example checks.toml
    example_toml = (
        Path(__file__).resolve().parents[2]
        / "skills"
        / "python-healthcheck"
        / "examples"
        / "checks.toml"
    )
    runner = CheckRunner()
    loaded = runner.load_checks(example_toml)
    assert len(loaded) == 28
    assert [c.__name__ for c in runner.checkers[:3]] == [
        "homepage_keyword_exists",
        "homepage_no_maintenance",
        "status_page_sla",
    ]

    # JSON config + standalone load_checks without runner
    json_cfg = tmp_path / "checks.json"
    json_cfg.write_text(
        json.dumps(
            {
                "checks": [
                    {"type": "disk", "name": "local_disk", "path": "."},
                    {"type": "memory", "name": "local_mem", "max_rss_mb": 4096},
                ]
            }
        )
    )
    standalone = load_checks(json_cfg)
    assert [c.__name__ for c in standalone] == ["local_disk", "local_mem"]

    # Bulk add_checks with shared runner options
    bulk_runner = CheckRunner(cache=False)
    bulk_runner.add_checks(standalone, critical=False, tags=["system"])
    assert len(bulk_runner.run(tags="system")["results"]) == 2

    # Error cases
    with pytest.raises(ValueError, match="traversal"):
        load_checks(tmp_path / ".." / "checks.toml")

    bad_ext = tmp_path / "checks.yaml"
    bad_ext.write_text("checks: []")
    with pytest.raises(ValueError, match="toml or .json"):
        load_checks(bad_ext)

    bad_root = tmp_path / "bad_root.json"
    bad_root.write_text(json.dumps({"not_checks": []}))
    with pytest.raises(ValueError, match="checks"):
        load_checks(bad_root)

    missing_type = tmp_path / "missing_type.json"
    missing_type.write_text(json.dumps({"checks": [{}]}))
    with pytest.raises(ValueError, match="type"):
        load_checks(missing_type)

    unknown_type = tmp_path / "unknown.json"
    unknown_type.write_text(json.dumps({"checks": [{"type": "bogus"}]}))
    with pytest.raises(ValueError, match="Unknown check type"):
        load_checks(unknown_type)


def test_import_cloudflare_zones(monkeypatch):
    with pytest.raises(ValueError):
        import_cloudflare_zones(" ")
    with pytest.raises(ValueError):
        import_cloudflare_zones("tok", include_http=False, include_tls=False)
    with pytest.raises(ValueError):
        import_cloudflare_zones("tok", api_base_url="ftp://api.cloudflare.com")

    pages = [
        {
            "success": True,
            "result": [{"name": "example.com"}],
            "result_info": {"page": 1, "total_pages": 2},
        },
        {
            "success": True,
            "result": [{"name": "example.org"}],
            "result_info": {"page": 2, "total_pages": 2},
        },
    ]
    seen_urls = []

    def fake_urlopen(req, timeout, context):
        seen_urls.append(req.full_url)
        assert req.get_header("Authorization") == "Bearer secret-cf-token"
        idx = len(seen_urls) - 1
        return _FakeResponse(200, json.dumps(pages[idx]).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    checks = import_cloudflare_zones("secret-cf-token")
    assert [c.__name__ for c in checks] == [
        "http_example_com",
        "tls_example_com",
        "http_example_org",
        "tls_example_org",
    ]
    assert len(seen_urls) == 2

    # Cloudflare API error
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda req, timeout, context: _FakeResponse(
            200, json.dumps({"success": False}).encode()
        ),
    )
    with pytest.raises(RuntimeError, match="Cloudflare API"):
        import_cloudflare_zones("secret-cf-token")


def test_security_headers_redirect_and_cors_checks(monkeypatch):
    with pytest.raises(ValueError):
        security_headers_check("ftp://example.com")
    with pytest.raises(ValueError):
        security_headers_check("https://example.com", hsts_min_max_age=-1)
    with pytest.raises(ValueError):
        cors_check("ftp://example.com")
    with pytest.raises(ValueError):
        cors_check("https://example.com", origin=" ")

    resp_headers = {
        "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'self'",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Cross-Origin-Opener-Policy": "same-origin",
        "Permissions-Policy": "geolocation=()",
        "Set-Cookie": "sid=abc; Secure; HttpOnly; SameSite=Lax",
    }

    def fake_build_opener(*handlers):
        opener = MagicMock()
        opener.open.return_value = _FakeResponse(200, b"ok", resp_headers)
        return opener

    monkeypatch.setattr(urllib.request, "build_opener", fake_build_opener)
    check = security_headers_check(
        "https://api.example.com",
        require_csp=True,
        require_frame_options=True,
        require_referrer_policy=True,
        require_coop=True,
        require_permissions_policy=True,
        require_secure_cookies=True,
        forbidden_headers=("X-Powered-By",),
    )
    assert check.__name__ == "security_headers_api_example_com"
    assert check()[0] is True

    # Missing required header
    resp_headers.pop("Content-Security-Policy")
    passed, output = check()
    assert passed is False
    assert "Content-Security-Policy" in output["reason"]
    resp_headers["Content-Security-Policy"] = "default-src 'self'"

    # Weak HSTS max-age
    resp_headers["Strict-Transport-Security"] = "max-age=3600"
    passed, output = check()
    assert passed is False
    assert "HSTS max-age" in output["reason"]
    resp_headers["Strict-Transport-Security"] = "max-age=31536000"

    # Forbidden header exposed
    resp_headers["X-Powered-By"] = "Express"
    passed, output = check()
    assert passed is False
    assert "Forbidden header 'X-Powered-By'" in output["reason"]
    resp_headers.pop("X-Powered-By")

    # Insecure cookie
    resp_headers["Set-Cookie"] = "sid=abc; HttpOnly"
    passed, output = check()
    assert passed is False
    assert "Set-Cookie missing" in output["reason"]

    # Network error on security_headers_check
    def failing_opener(*handlers):
        opener = MagicMock()
        opener.open.side_effect = urllib.error.URLError("down")
        return opener

    monkeypatch.setattr(urllib.request, "build_opener", failing_opener)
    passed, output = check()
    assert passed is False
    assert "down" in output["error"]

    # https_redirect_check
    def redirect_opener(*handlers):
        opener = MagicMock()
        opener.open.side_effect = urllib.error.HTTPError(
            "http://example.com/",
            301,
            "Moved",
            {"Location": "https://example.com/"},
            io.BytesIO(b""),
        )
        return opener

    monkeypatch.setattr(urllib.request, "build_opener", redirect_opener)
    redir = https_redirect_check("example.com", path="login")
    assert redir.__name__ == "https_redirect_example_com"
    assert redir()[0] is True

    # cors_check: safe, reflected origin, wildcard, network error
    cors_headers = {}

    def cors_opener(*handlers):
        opener = MagicMock()
        opener.open.return_value = _FakeResponse(200, b"ok", cors_headers)
        return opener

    monkeypatch.setattr(urllib.request, "build_opener", cors_opener)
    c_check = cors_check("https://api.example.com")
    assert c_check.__name__ == "cors_api_example_com"
    assert c_check()[0] is True

    cors_headers["Access-Control-Allow-Origin"] = "https://untrusted.example"
    passed, output = c_check()
    assert passed is False
    assert "Reflected untrusted CORS origin" in output["reason"]

    cors_headers["Access-Control-Allow-Origin"] = "*"
    passed, output = c_check()
    assert passed is False
    assert "wildcard CORS" in output["reason"]
    assert cors_check("https://api.example.com", allow_wildcard=True)()[0] is True

    monkeypatch.setattr(urllib.request, "build_opener", failing_opener)
    passed, output = c_check()
    assert passed is False
    assert "down" in output["error"]


def test_security_txt_and_audit_domain(monkeypatch):
    with pytest.raises(ValueError):
        security_txt_check("example.com", min_days_remaining=-1)

    future = (datetime.now(timezone.utc) + timedelta(days=45)).strftime("%Y-%m-%dT%H:%M:%Sz")
    body = f"Contact: mailto:sec@example.com\nExpires: {future}\n".encode()
    status = [200]
    current_body = [body]

    def fake_opener(*handlers):
        opener = MagicMock()
        opener.open.return_value = _FakeResponse(status[0], current_body[0])
        return opener

    monkeypatch.setattr(urllib.request, "build_opener", fake_opener)
    check = security_txt_check("example.com", min_days_remaining=14)
    assert check.__name__ == "security_txt_example_com"
    passed, output = check()
    assert passed is True
    assert 44 <= output["days_remaining"] <= 46

    # Expiring too soon
    passed, output = security_txt_check("example.com", min_days_remaining=90)()
    assert passed is False
    assert "security.txt expires in" in output["reason"]

    # Non-200 status
    status[0] = 404
    passed, output = check()
    assert passed is False
    assert output["reason"] == "HTTP 404"
    status[0] = 200

    # Missing Contact
    current_body[0] = f"Expires: {future}\n".encode()
    passed, output = check()
    assert passed is False
    assert "Missing Contact" in output["reason"]

    # Missing Expires
    current_body[0] = b"Contact: mailto:sec@example.com\n"
    passed, output = check()
    assert passed is False
    assert "Missing Expires" in output["reason"]

    # Invalid Expires date
    current_body[0] = b"Contact: mailto:sec@example.com\nExpires: bad-date\n"
    passed, output = check()
    assert passed is False
    assert "error" in output

    # Network error
    def err_opener(*handlers):
        opener = MagicMock()
        opener.open.side_effect = urllib.error.URLError("offline")
        return opener

    monkeypatch.setattr(urllib.request, "build_opener", err_opener)
    passed, output = check()
    assert passed is False
    assert "offline" in output["error"]

    # audit_domain registers 8 checks with expected criticality and tags
    runner = CheckRunner()
    suite = audit_domain("example.com", runner=runner, tags="prod")
    assert len(suite) == 8
    assert len(runner.checkers) == 8
    assert runner.checkers[0].__name__ == "example_com_dns"
    assert runner.checkers[-1].__name__ == "example_com_domain_expiry"
    assert "prod" in runner._options["example_com_tls"].tags
    assert runner._options["example_com_tls"].critical is True
    assert runner._options["example_com_tls"].group == "Domain audit · example.com"
    assert runner._options["example_com_security_headers"].critical is False

    # Standalone audit_domain without runner
    assert len(audit_domain("example.org")) == 8

    # audit_host registers disk + memory under Host audit group
    host_runner = CheckRunner()
    assert len(audit_host(runner=host_runner, tags="local")) == 2
    assert host_runner._options["host_disk"].group.startswith("Host audit · ")
    assert host_runner._options["host_memory_rss"].critical is False
    assert len(audit_host()) == 2


def test_builtin_timeouts_default_to_30_seconds():
    defaults = {
        name: inspect.signature(func).parameters["timeout"].default
        for name, func in vars(checks_module).items()
        if inspect.isfunction(func)
        and func.__module__ == checks_module.__name__
        and not name.startswith("_")
        and "timeout" in inspect.signature(func).parameters
    }
    assert len(defaults) == 12
    assert set(defaults.values()) == {30.0}

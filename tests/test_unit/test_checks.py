import io
import ssl
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from healthcheck import CheckRunner
from healthcheck.checks import _NoRedirectHandler, http_check, tls_certificate_check


class _FakeResponse:
    def __init__(self, status: int, body: bytes):
        self.status = status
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
    for bad_bytes in (0, -10, False, "100"):
        with pytest.raises(ValueError):
            http_check("https://example.com", max_bytes=bad_bytes)
    for bad_name in ("", "   ", 42):
        with pytest.raises(ValueError):
            http_check("https://example.com", name=bad_name)


def test_http_check_status_keywords_redirects_and_headers(monkeypatch):
    seen_handlers = []

    def fake_build_opener(*handlers):
        seen_handlers.append(handlers)
        no_redirect = any(isinstance(h, _NoRedirectHandler) for h in handlers)
        opener = MagicMock()

        def fake_open(req, timeout):
            url = req.full_url
            if url.endswith("/ok"):
                return _FakeResponse(200, b"Service is Operational")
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
                raise TimeoutError("timed out")
            raise urllib.error.HTTPError(url, 500, "Error", {}, io.BytesIO(b"internal error"))

        opener.open.side_effect = fake_open
        return opener

    monkeypatch.setattr(urllib.request, "build_opener", fake_build_opener)

    # Verify _NoRedirectHandler suppresses redirects
    assert _NoRedirectHandler().redirect_request(None, None, 302, "Found", {}, "/ok") is None

    # Basic status check + default name
    basic = http_check("https://api.example.com/ok")
    assert basic.__name__ == "http_api_example_com"
    passed, output = basic()
    assert passed is True
    assert output["status_code"] == 200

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

    # Custom headers sent, never leaked in output; verify_tls=False path
    passed, output = http_check(
        "https://api.example.com/auth",
        expected_status=range(200, 300),
        headers={"Authorization": "Bearer secret"},
        keyword="authorized",
        verify_tls=False,
    )()
    assert passed is True
    assert "secret" not in str(output)

    # Timeout failure
    passed, output = http_check("https://api.example.com/slow", timeout=0.05)()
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
        tls_certificate_check("example.com", timeout=0)
    with pytest.raises(ValueError):
        tls_certificate_check("example.com", name=" ")


def test_tls_certificate_check_expiry_and_errors(monkeypatch):
    future = datetime.now(timezone.utc) + timedelta(days=30)
    cert_date = future.strftime("%b %d %H:%M:%S %Y GMT")

    class FakeTLSSocket:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def getpeercert(self):
            return {"notAfter": cert_date}

    class FakeSocket:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    fake_ctx = MagicMock()
    fake_ctx.wrap_socket.return_value = FakeTLSSocket()
    monkeypatch.setattr(ssl, "create_default_context", lambda: fake_ctx)
    monkeypatch.setattr("socket.create_connection", lambda addr, timeout: FakeSocket())

    ok_check = tls_certificate_check("api.example.com", min_days_remaining=14)
    assert ok_check.__name__ == "tls_api_example_com"
    passed, output = ok_check()
    assert passed is True
    assert 29 <= output["days_remaining"] <= 31
    assert output["expires_at"].endswith("Z")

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

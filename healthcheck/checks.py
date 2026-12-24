"""Built-in, stdlib-only HTTP and TLS certificate health check factories."""

import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable
from datetime import datetime, timezone


def _slug(value):
    return re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower() or "check"


def _validate_name(name, default):
    if name is None:
        return default
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name must be a nonempty string")
    return name


def _validate_timeout(timeout):
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        raise ValueError("timeout must be a positive number")
    return float(timeout)


def _validate_statuses(expected_status):
    if isinstance(expected_status, bool):
        raise ValueError("expected_status must be an integer or collection of integers")
    if isinstance(expected_status, int):
        return frozenset({expected_status})
    if isinstance(expected_status, Iterable) and not isinstance(expected_status, (str, bytes)):
        values = list(expected_status)
        if values and all(isinstance(s, int) and not isinstance(s, bool) for s in values):
            return frozenset(values)
    raise ValueError("expected_status must be an integer or collection of integers")


def _validate_keyword(value, param):
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise ValueError(f"{param} must be a nonempty string")
    return value


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_check(
    url: str,
    *,
    name: str | None = None,
    method: str = "GET",
    expected_status: int | Iterable[int] = 200,
    keyword: str | None = None,
    keyword_absent: str | None = None,
    case_sensitive: bool = True,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
    follow_redirects: bool = True,
    verify_tls: bool = True,
    max_bytes: int = 1_048_576,
):
    """Create a health check for an HTTP(S) endpoint with optional keyword assertions."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("url must use http or https with a valid hostname")
    statuses = _validate_statuses(expected_status)
    must_exist = _validate_keyword(keyword, "keyword")
    must_not_exist = _validate_keyword(keyword_absent, "keyword_absent")
    timeout_s = _validate_timeout(timeout)
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 1:
        raise ValueError("max_bytes must be a positive integer")
    check_name = _validate_name(name, f"http_{_slug(parsed.hostname)}")
    request_headers = dict(headers or {})
    read_body = must_exist is not None or must_not_exist is not None

    def check():
        start = time.perf_counter()
        context = (
            ssl.create_default_context() if verify_tls else ssl._create_unverified_context()
        )
        handlers = [urllib.request.HTTPSHandler(context=context)]
        if not follow_redirects:
            handlers.append(_NoRedirectHandler())
        opener = urllib.request.build_opener(*handlers)
        req = urllib.request.Request(url, headers=request_headers, method=method)
        try:
            try:
                with opener.open(req, timeout=timeout_s) as response:
                    status = response.status
                    body = response.read(max_bytes) if read_body else b""
            except urllib.error.HTTPError as err:
                status = err.code
                body = err.read(max_bytes) if read_body else b""
                err.close()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return False, {"url": url, "error": str(exc), "latency_ms": latency_ms}

        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        result = {"url": url, "status_code": status, "latency_ms": latency_ms}
        if status not in statuses:
            result["reason"] = f"Unexpected HTTP status {status}"
            return False, result
        if read_body:
            text = body.decode("utf-8", errors="replace")
            haystack = text if case_sensitive else text.casefold()
            if must_exist is not None:
                needle = must_exist if case_sensitive else must_exist.casefold()
                if needle not in haystack:
                    result["reason"] = f"Keyword {must_exist!r} not found"
                    return False, result
            if must_not_exist is not None:
                forbidden = must_not_exist if case_sensitive else must_not_exist.casefold()
                if forbidden in haystack:
                    result["reason"] = f"Forbidden keyword {must_not_exist!r} found"
                    return False, result
        return True, result

    check.__name__ = check_name
    return check


def tls_certificate_check(
    host: str,
    port: int = 443,
    *,
    name: str | None = None,
    min_days_remaining: float = 14,
    timeout: float = 5.0,
):
    """Create a health check verifying TLS certificate validity and expiration."""
    if not isinstance(host, str) or not host.strip() or any(c in host for c in " :/"):
        raise ValueError("host must be a valid hostname without scheme or port")
    if isinstance(port, bool) or not isinstance(port, int) or not (1 <= port <= 65535):
        raise ValueError("port must be an integer between 1 and 65535")
    if (
        isinstance(min_days_remaining, bool)
        or not isinstance(min_days_remaining, (int, float))
        or min_days_remaining < 0
    ):
        raise ValueError("min_days_remaining must be a non-negative number")
    timeout_s = _validate_timeout(timeout)
    check_name = _validate_name(name, f"tls_{_slug(host)}")

    def check():
        context = ssl.create_default_context()
        try:
            with (
                socket.create_connection((host, port), timeout=timeout_s) as sock,
                context.wrap_socket(sock, server_hostname=host) as tls_sock,
            ):
                cert = tls_sock.getpeercert()
        except (ssl.SSLError, TimeoutError, OSError) as exc:
            return False, {"host": host, "port": port, "error": str(exc)}

        not_after = cert["notAfter"]
        expires_ts = ssl.cert_time_to_seconds(not_after)
        expires_at = datetime.fromtimestamp(expires_ts, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        days_remaining = round((expires_ts - time.time()) / 86400, 2)
        result = {
            "host": host,
            "port": port,
            "expires_at": expires_at,
            "days_remaining": days_remaining,
        }
        if days_remaining < min_days_remaining:
            result["reason"] = (
                f"Certificate expires in {days_remaining} days "
                f"(minimum {min_days_remaining} days)"
            )
            return False, result
        return True, result

    check.__name__ = check_name
    return check

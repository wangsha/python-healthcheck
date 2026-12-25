"""Built-in, stdlib-only HTTP, API, TLS, TCP, UDP, and DNS health check factories."""

import asyncio
import json
import os
import re
import resource
import shutil
import smtplib
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path


def _slug(value):
    return re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower() or "check"


def _validate_name(name, default):
    if name is None:
        return default
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name must be a nonempty string")
    return name


def _validate_positive_number(value, param):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise ValueError(f"{param} must be a positive number")
    return float(value)


def _validate_host(host):
    if not isinstance(host, str) or not host.strip() or any(c in host for c in " :/"):
        raise ValueError("host must be a valid hostname without scheme or port")
    return host


def _validate_port(port):
    if isinstance(port, bool) or not isinstance(port, int) or not (1 <= port <= 65535):
        raise ValueError("port must be an integer between 1 and 65535")
    return port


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


def _lookup_json_path(data, path):
    current = data
    for segment in path.split("."):
        if isinstance(current, Mapping) and segment in current:
            current = current[segment]
        else:
            return False, None
    return True, current


def _tls_context():
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.check_hostname = True
    context.verify_mode = ssl.CERT_REQUIRED
    return context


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
    headers: Mapping[str, str] | None = None,
    body: bytes | str | None = None,
    json_body=None,
    response_headers: Mapping[str, str] | None = None,
    json_checks: Mapping[str, object] | None = None,
    max_latency_ms: float | None = None,
    timeout: float = 10.0,
    follow_redirects: bool = True,
    ssl_context: ssl.SSLContext | None = None,
    max_bytes: int = 1_048_576,
):
    """Create a health check for an HTTP(S) or JSON API endpoint."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("url must use http or https with a valid hostname")
    statuses = _validate_statuses(expected_status)
    must_exist = _validate_keyword(keyword, "keyword")
    must_not_exist = _validate_keyword(keyword_absent, "keyword_absent")
    timeout_s = _validate_positive_number(timeout, "timeout")
    latency_limit = (
        None
        if max_latency_ms is None
        else _validate_positive_number(max_latency_ms, "max_latency_ms")
    )
    if body is not None and json_body is not None:
        raise ValueError("Specify at most one of body or json_body")
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 1:
        raise ValueError("max_bytes must be a positive integer")
    check_name = _validate_name(name, f"http_{_slug(parsed.hostname)}")
    request_headers = dict(headers or {})
    if json_body is not None:
        payload = json.dumps(json_body).encode("utf-8")
        if not any(k.lower() == "content-type" for k in request_headers):
            request_headers["Content-Type"] = "application/json"
    elif isinstance(body, str):
        payload = body.encode("utf-8")
    else:
        payload = body
    expected_headers = dict(response_headers or {})
    expected_json = dict(json_checks or {})
    read_body = must_exist is not None or must_not_exist is not None or bool(expected_json)

    def check():
        start = time.perf_counter()
        context = ssl_context if ssl_context is not None else _tls_context()
        handlers = [urllib.request.HTTPSHandler(context=context)]
        if not follow_redirects:
            handlers.append(_NoRedirectHandler())
        opener = urllib.request.build_opener(*handlers)
        req = urllib.request.Request(url, data=payload, headers=request_headers, method=method)
        try:
            try:
                with opener.open(req, timeout=timeout_s) as response:
                    status = response.status
                    resp_headers = {k.lower(): v for k, v in response.headers.items()}
                    raw = response.read(max_bytes) if read_body else b""
            except urllib.error.HTTPError as err:
                status = err.code
                resp_headers = {k.lower(): v for k, v in err.headers.items()}
                raw = err.read(max_bytes) if read_body else b""
                err.close()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return False, {"url": url, "error": str(exc), "latency_ms": latency_ms}

        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        result = {"url": url, "status_code": status, "latency_ms": latency_ms}
        if status not in statuses:
            result["reason"] = f"Unexpected HTTP status {status}"
            return False, result
        if latency_limit is not None and latency_ms > latency_limit:
            result["reason"] = f"Response took {latency_ms}ms (max {latency_limit}ms)"
            return False, result
        for header_name, expected_val in expected_headers.items():
            actual_val = resp_headers.get(header_name.lower())
            if actual_val is None or expected_val not in actual_val:
                result["reason"] = f"Header {header_name!r} did not match {expected_val!r}"
                return False, result
        if read_body:
            text = raw.decode("utf-8", errors="replace")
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
            if expected_json:
                try:
                    parsed_json = json.loads(text)
                except ValueError as exc:
                    result["reason"] = f"Invalid JSON response: {exc}"
                    return False, result
                for path, expected_val in expected_json.items():
                    found, actual_val = _lookup_json_path(parsed_json, path)
                    if not found or actual_val != expected_val:
                        result["reason"] = f"JSON field {path!r} did not match {expected_val!r}"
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
    _validate_host(host)
    _validate_port(port)
    if (
        isinstance(min_days_remaining, bool)
        or not isinstance(min_days_remaining, (int, float))
        or min_days_remaining < 0
    ):
        raise ValueError("min_days_remaining must be a non-negative number")
    timeout_s = _validate_positive_number(timeout, "timeout")
    check_name = _validate_name(name, f"tls_{_slug(host)}")

    def check():
        context = _tls_context()
        try:
            with (
                socket.create_connection((host, port), timeout=timeout_s) as sock,
                context.wrap_socket(sock, server_hostname=host) as tls_sock,
            ):
                cert = tls_sock.getpeercert()
        except (ssl.SSLError, TimeoutError, OSError) as exc:
            return False, {"host": host, "port": port, "error": str(exc)}

        expires_ts = ssl.cert_time_to_seconds(cert["notAfter"])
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


def tcp_check(
    host: str,
    port: int,
    *,
    name: str | None = None,
    timeout: float = 3.0,
    max_latency_ms: float | None = None,
):
    """Create a TCP port connectivity health check."""
    _validate_host(host)
    _validate_port(port)
    timeout_s = _validate_positive_number(timeout, "timeout")
    latency_limit = (
        None
        if max_latency_ms is None
        else _validate_positive_number(max_latency_ms, "max_latency_ms")
    )
    check_name = _validate_name(name, f"tcp_{_slug(host)}_{port}")

    def check():
        start = time.perf_counter()
        try:
            with socket.create_connection((host, port), timeout=timeout_s):
                pass
        except (TimeoutError, OSError) as exc:
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return False, {
                "host": host,
                "port": port,
                "error": str(exc),
                "latency_ms": latency_ms,
            }
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        result = {"host": host, "port": port, "latency_ms": latency_ms}
        if latency_limit is not None and latency_ms > latency_limit:
            result["reason"] = f"Connect took {latency_ms}ms (max {latency_limit}ms)"
            return False, result
        return True, result

    check.__name__ = check_name
    return check


def udp_check(
    host: str,
    port: int,
    *,
    payload: bytes = b"",
    expected_response: bytes | None = None,
    expect_response: bool = False,
    name: str | None = None,
    timeout: float = 3.0,
    max_bytes: int = 4096,
):
    """Create a UDP port health check with optional response verification."""
    _validate_host(host)
    _validate_port(port)
    if not isinstance(payload, bytes):
        raise TypeError("payload must be bytes")
    if expected_response is not None and not isinstance(expected_response, bytes):
        raise TypeError("expected_response must be bytes")
    timeout_s = _validate_positive_number(timeout, "timeout")
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 1:
        raise ValueError("max_bytes must be a positive integer")
    check_name = _validate_name(name, f"udp_{_slug(host)}_{port}")
    await_reply = expect_response or expected_response is not None

    def check():
        start = time.perf_counter()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(timeout_s)
                sock.sendto(payload, (host, port))
                reply = sock.recvfrom(max_bytes)[0] if await_reply else b""
        except (TimeoutError, OSError) as exc:
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return False, {
                "host": host,
                "port": port,
                "error": str(exc),
                "latency_ms": latency_ms,
            }
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        result = {"host": host, "port": port, "latency_ms": latency_ms}
        if expected_response is not None and expected_response not in reply:
            result["reason"] = "Expected UDP response not received"
            return False, result
        return True, result

    check.__name__ = check_name
    return check


def dns_check(
    host: str,
    *,
    expected: str | Iterable[str] | None = None,
    name: str | None = None,
):
    """Create a DNS resolution health check with optional expected IP assertions."""
    _validate_host(host)
    if expected is None:
        expected_ips = None
    elif isinstance(expected, str):
        if not expected.strip():
            raise ValueError(
                "expected must be a nonempty IP string or collection of IP strings"
            )
        expected_ips = frozenset({expected})
    elif isinstance(expected, Iterable) and not isinstance(expected, bytes):
        values = list(expected)
        if not values or not all(isinstance(v, str) and v.strip() for v in values):
            raise ValueError(
                "expected must be a nonempty IP string or collection of IP strings"
            )
        expected_ips = frozenset(values)
    else:
        raise ValueError("expected must be a nonempty IP string or collection of IP strings")
    check_name = _validate_name(name, f"dns_{_slug(host)}")

    def check():
        start = time.perf_counter()
        try:
            infos = socket.getaddrinfo(host, None)
        except OSError as exc:
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return False, {"host": host, "error": str(exc), "latency_ms": latency_ms}
        addresses = sorted({info[4][0] for info in infos})
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        result = {"host": host, "addresses": addresses, "latency_ms": latency_ms}
        if expected_ips is not None and not expected_ips.issubset(addresses):
            missing = sorted(expected_ips - set(addresses))
            result["reason"] = f"Expected DNS address(es) missing: {', '.join(missing)}"
            return False, result
        return True, result

    check.__name__ = check_name
    return check


def disk_space_check(
    path: str | os.PathLike[str] = ".",
    *,
    min_free_percent: float = 10.0,
    min_free_bytes: int | None = None,
    name: str | None = None,
):
    """Create a disk space health check using shutil.disk_usage."""
    if (
        isinstance(min_free_percent, bool)
        or not isinstance(min_free_percent, (int, float))
        or not (0 <= min_free_percent <= 100)
    ):
        raise ValueError("min_free_percent must be between 0 and 100")
    if min_free_bytes is not None and (
        isinstance(min_free_bytes, bool)
        or not isinstance(min_free_bytes, int)
        or min_free_bytes < 0
    ):
        raise ValueError("min_free_bytes must be a non-negative integer")
    target = os.fspath(path)
    check_name = _validate_name(name, f"disk_{_slug(target)}")

    def check():
        try:
            usage = shutil.disk_usage(target)
        except OSError as exc:
            return False, {"path": target, "error": str(exc)}
        free_percent = round(100 * usage.free / usage.total, 2)
        result = {
            "path": target,
            "free_percent": free_percent,
            "free_bytes": usage.free,
            "total_bytes": usage.total,
        }
        if free_percent < min_free_percent:
            result["reason"] = f"Free disk space {free_percent}% is below {min_free_percent}%"
            return False, result
        if min_free_bytes is not None and usage.free < min_free_bytes:
            result["reason"] = (
                f"Free disk space {usage.free} bytes is below {min_free_bytes} bytes"
            )
            return False, result
        return True, result

    check.__name__ = check_name
    return check


def event_loop_lag_check(*, max_lag_ms: float = 500.0, name: str | None = None):
    """Create an async health check measuring asyncio event loop responsiveness."""
    limit_ms = _validate_positive_number(max_lag_ms, "max_lag_ms")
    check_name = _validate_name(name, "event_loop_lag")

    async def check():
        loop = asyncio.get_running_loop()
        start = loop.time()
        await asyncio.sleep(0)
        lag_ms = round((loop.time() - start) * 1000, 3)
        result = {"lag_ms": lag_ms, "max_lag_ms": limit_ms}
        if lag_ms > limit_ms:
            result["reason"] = f"Event loop lag {lag_ms}ms exceeded {limit_ms}ms"
            return False, result
        return True, result

    check.__name__ = check_name
    return check


def heartbeat_check(
    max_age_seconds: float,
    *,
    name: str = "heartbeat",
    initial_beat: bool = True,
):
    """Create an in-process dead-man's switch check; workers call check.beat()."""
    limit_s = _validate_positive_number(max_age_seconds, "max_age_seconds")
    if not isinstance(initial_beat, bool):
        raise TypeError("initial_beat must be a boolean")
    check_name = _validate_name(name, "heartbeat")
    lock = threading.Lock()
    last_beat = time.monotonic() if initial_beat else None

    def beat():
        nonlocal last_beat
        with lock:
            last_beat = time.monotonic()

    def check():
        with lock:
            recorded = last_beat
        if recorded is None:
            return False, {"reason": "No heartbeat recorded yet", "max_age_seconds": limit_s}
        age_seconds = round(time.monotonic() - recorded, 3)
        result = {"age_seconds": age_seconds, "max_age_seconds": limit_s}
        if age_seconds > limit_s:
            result["reason"] = f"Last heartbeat was {age_seconds}s ago (max {limit_s}s)"
            return False, result
        return True, result

    check.__name__ = check_name
    check.beat = beat
    return check


def file_freshness_check(
    path: str | os.PathLike[str],
    *,
    max_age_seconds: float,
    name: str | None = None,
):
    """Create a cross-process dead-man's switch check using a file's modification time."""
    limit_s = _validate_positive_number(max_age_seconds, "max_age_seconds")
    target = os.fspath(path)
    check_name = _validate_name(name, f"file_{_slug(Path(target).name)}")

    def check():
        try:
            mtime = os.path.getmtime(target)
        except OSError as exc:
            return False, {"path": target, "error": str(exc)}
        age_seconds = round(max(0.0, time.time() - mtime), 3)
        result = {"path": target, "age_seconds": age_seconds, "max_age_seconds": limit_s}
        if age_seconds > limit_s:
            result["reason"] = f"File last modified {age_seconds}s ago (max {limit_s}s)"
            return False, result
        return True, result

    check.__name__ = check_name
    return check


def memory_check(*, max_rss_mb: float, name: str | None = None):
    """Create a process RSS memory health check using stdlib resource.getrusage."""
    limit_mb = _validate_positive_number(max_rss_mb, "max_rss_mb")
    check_name = _validate_name(name, "memory_rss")

    def check():
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        divisor = 1024 * 1024 if sys.platform == "darwin" else 1024
        rss_mb = round(rss / divisor, 2)
        result = {"rss_mb": rss_mb, "max_rss_mb": limit_mb}
        if rss_mb > limit_mb:
            result["reason"] = f"Process RSS {rss_mb}MB exceeded {limit_mb}MB"
            return False, result
        return True, result

    check.__name__ = check_name
    return check


def domain_expiry_check(
    domain: str,
    *,
    min_days_remaining: float = 30,
    timeout: float = 10.0,
    rdap_base_url: str = "https://rdap.org/domain/",
    name: str | None = None,
):
    """Create a domain expiration check using RDAP over HTTPS."""
    _validate_host(domain)
    if (
        isinstance(min_days_remaining, bool)
        or not isinstance(min_days_remaining, (int, float))
        or min_days_remaining < 0
    ):
        raise ValueError("min_days_remaining must be a non-negative number")
    timeout_s = _validate_positive_number(timeout, "timeout")
    parsed_rdap = urllib.parse.urlsplit(rdap_base_url)
    if parsed_rdap.scheme not in {"http", "https"} or not parsed_rdap.hostname:
        raise ValueError("rdap_base_url must use http or https with a valid hostname")
    check_name = _validate_name(name, f"domain_{_slug(domain)}")
    endpoint = f"{rdap_base_url.rstrip('/')}/{domain}"

    def check():
        req = urllib.request.Request(endpoint, headers={"Accept": "application/rdap+json"})
        try:
            with urllib.request.urlopen(
                req, timeout=timeout_s, context=_tls_context()
            ) as response:
                data = json.loads(response.read(1_048_576).decode("utf-8", errors="replace"))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            return False, {"domain": domain, "error": str(exc)}

        expiration = next(
            (
                event.get("eventDate")
                for event in data.get("events", [])
                if isinstance(event, Mapping) and event.get("eventAction") == "expiration"
            ),
            None,
        )
        if not isinstance(expiration, str):
            return False, {"domain": domain, "reason": "No expiration event in RDAP response"}
        try:
            expires_dt = datetime.fromisoformat(expiration.replace("Z", "+00:00"))
        except ValueError as exc:
            return False, {"domain": domain, "error": str(exc)}
        days_remaining = round((expires_dt.timestamp() - time.time()) / 86400, 2)
        result = {
            "domain": domain,
            "expires_at": expires_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "days_remaining": days_remaining,
        }
        if days_remaining < min_days_remaining:
            result["reason"] = (
                f"Domain expires in {days_remaining} days (minimum {min_days_remaining} days)"
            )
            return False, result
        return True, result

    check.__name__ = check_name
    return check


def smtp_check(
    host: str,
    port: int = 587,
    *,
    use_tls: bool = True,
    timeout: float = 5.0,
    name: str | None = None,
):
    """Create an SMTP server connectivity check using smtplib NOOP."""
    _validate_host(host)
    _validate_port(port)
    if not isinstance(use_tls, bool):
        raise TypeError("use_tls must be a boolean")
    timeout_s = _validate_positive_number(timeout, "timeout")
    check_name = _validate_name(name, f"smtp_{_slug(host)}_{port}")

    def check():
        start = time.perf_counter()
        try:
            with smtplib.SMTP(host, port, timeout=timeout_s) as client:
                if use_tls:
                    client.starttls(context=_tls_context())
                code, _ = client.noop()
        except (smtplib.SMTPException, ssl.SSLError, TimeoutError, OSError) as exc:
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return False, {
                "host": host,
                "port": port,
                "error": str(exc),
                "latency_ms": latency_ms,
            }
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        result = {"host": host, "port": port, "smtp_code": code, "latency_ms": latency_ms}
        if not (200 <= code < 300):
            result["reason"] = f"Unexpected SMTP NOOP code {code}"
            return False, result
        return True, result

    check.__name__ = check_name
    return check


_CHECK_FACTORIES = {
    "http": http_check,
    "tls": tls_certificate_check,
    "tcp": tcp_check,
    "udp": udp_check,
    "dns": dns_check,
    "disk": disk_space_check,
    "event_loop": event_loop_lag_check,
    "file": file_freshness_check,
    "memory": memory_check,
    "domain": domain_expiry_check,
    "smtp": smtp_check,
}

_RUNNER_KEYS = {"critical", "failure_threshold", "tags"}


def _read_config(path: Path):
    if ".." in path.parts:
        raise ValueError("Config path must not contain parent directory traversal ('..')")
    resolved = path.resolve(strict=True)
    suffix = resolved.suffix.lower()
    if suffix not in {".toml", ".json"}:
        raise ValueError("Config file must have a .toml or .json extension")
    text = resolved.read_text(encoding="utf-8")
    if suffix == ".json":
        return json.loads(text)
    from .version import tomllib

    return tomllib.loads(text)


def load_checks(path: str | os.PathLike[str], *, runner=None):
    """Build checks from a TOML or JSON config file and optionally register them."""
    config = _read_config(Path(path))
    entries = config.get("checks") if isinstance(config, Mapping) else None
    if not isinstance(entries, list):
        raise ValueError("Config must contain a 'checks' list")

    built = []
    for entry in entries:
        if not isinstance(entry, Mapping) or "type" not in entry:
            raise ValueError("Each check entry must be a mapping with a 'type' field")
        kind = entry["type"]
        factory = _CHECK_FACTORIES.get(kind)
        if factory is None:
            raise ValueError(f"Unknown check type {kind!r}")
        runner_opts = {k: entry[k] for k in _RUNNER_KEYS if k in entry}
        check_opts = {k: v for k, v in entry.items() if k != "type" and k not in _RUNNER_KEYS}
        if kind == "udp":
            for field in ("payload", "expected_response"):
                if isinstance(check_opts.get(field), str):
                    check_opts[field] = check_opts[field].encode("utf-8")
        check = factory(**check_opts)
        if runner is not None:
            runner.add_check(check, **runner_opts)
        built.append(check)
    return built


def import_cloudflare_zones(
    api_token: str,
    *,
    include_http: bool = True,
    include_tls: bool = True,
    min_days_remaining: float = 14,
    timeout: float = 10.0,
    api_base_url: str = "https://api.cloudflare.com/client/v4",
):
    """Import active Cloudflare DNS zones as HTTP and/or TLS health checks."""
    if not isinstance(api_token, str) or not api_token.strip():
        raise ValueError("api_token must be a nonempty string")
    if not include_http and not include_tls:
        raise ValueError("Enable at least one of include_http or include_tls")
    timeout_s = _validate_positive_number(timeout, "timeout")
    parsed_api = urllib.parse.urlsplit(api_base_url)
    if parsed_api.scheme not in {"http", "https"} or not parsed_api.hostname:
        raise ValueError("api_base_url must use http or https with a valid hostname")

    zones = []
    page = 1
    while True:
        url = f"{api_base_url.rstrip('/')}/zones?status=active&per_page=50&page={page}"
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Bearer {api_token}",
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout_s, context=_tls_context()) as response:
            data = json.loads(response.read(4_194_304).decode("utf-8", errors="replace"))
        if not data.get("success"):
            raise RuntimeError("Cloudflare API returned an error response")
        zones.extend(zone["name"] for zone in data.get("result", []) if zone.get("name"))
        total_pages = data.get("result_info", {}).get("total_pages", 1)
        if page >= total_pages:
            break
        page += 1

    checks = []
    for zone in zones:
        if include_http:
            checks.append(http_check(f"https://{zone}", timeout=timeout_s))
        if include_tls:
            checks.append(
                tls_certificate_check(
                    zone, min_days_remaining=min_days_remaining, timeout=timeout_s
                )
            )
    return checks

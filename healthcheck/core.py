"""Check execution, caching and formatting without a web framework."""

import asyncio
import inspect
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import wait as wait_for_futures
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from dataclasses import dataclass
from datetime import datetime, timezone
from math import ceil

DEFAULT_TIMEOUT = 30.0
# Lets a built-in check report its own timeout, with details, before the runner stops it.
_TIMEOUT_MARGIN = 1.0

_authorized_check = ContextVar("authorized_healthcheck", default=None)


@dataclass(frozen=True)
class _CheckOptions:
    timeout: float | None = None
    critical: bool = True
    failure_threshold: int | None = None
    tags: frozenset[str] = frozenset()
    group: str | None = None


def _validate_timeout(timeout):
    if timeout is None:
        return None
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        raise ValueError("timeout must be a positive number")
    return float(timeout)


def _validate_positive_int(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _sort_key(result):
    if not result["passed"]:
        return 0 if result.get("critical", True) else 1
    return 2


class _RunnerTimeout(Exception):
    """The runner stopped waiting. A check's own TimeoutError never becomes one."""

    def __init__(self, timeout):
        super().__init__(f"Check timed out after {timeout:g}s")


def basic_exception_handler(_, e):
    return False, str(e)


def format_results(results):
    """Format a snapshot without modifying cached check timestamps."""
    now = time.time()
    has_non_critical = False
    checks = []
    for result in results:
        critical = result.get("critical", True)
        check = {
            "checker": result["checker"],
            "output": result["output"],
            "passed": result["passed"],
            "duration_ms": result.get("duration_ms"),
            "checked_at": _utc_timestamp(result["timestamp"]),
            "expires_in_seconds": max(0, ceil(result["expires"] - now)),
        }
        if not critical:
            has_non_critical = True
            check["critical"] = False
            if not result["passed"]:
                check["degraded"] = True
        if result.get("tags"):
            check["tags"] = list(result["tags"])
        checks.append(check)
    durations = [check["duration_ms"] for check in checks]
    checks.sort(key=_sort_key)
    failed = [
        check["checker"]
        for check in checks
        if not check["passed"] and check.get("critical", True)
    ]
    degraded = [
        check["checker"]
        for check in checks
        if not check["passed"] and not check.get("critical", True)
    ]
    status = "failure" if failed else ("degraded" if degraded else "success")
    summary = {
        "total": len(checks),
        "passed": len(checks) - len(failed) - len(degraded),
        "failed": len(failed),
        "total_duration_ms": None if None in durations else round(sum(durations), 3),
    }
    report = {
        "status": status,
        "timestamp": _utc_timestamp(now),
        "summary": summary,
        "failed_checks": failed,
    }
    if has_non_critical:
        summary["degraded"] = len(degraded)
        report["degraded_checks"] = degraded
    report["results"] = checks
    return report


def _utc_timestamp(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_IETF_STATUS = {"success": "pass", "degraded": "warn", "failure": "fail"}


def format_health_json(results, *, version=None, service_id=None):
    """Format results as an IETF application/health+json document."""
    snapshot = format_results(results)
    checks = {}
    for row in snapshot["results"]:
        row_status = "pass" if row["passed"] else ("warn" if row.get("degraded") else "fail")
        entry = {
            "status": row_status,
            "time": row["checked_at"],
            "observedValue": row["duration_ms"],
            "observedUnit": "ms",
            "output": row["output"],
        }
        checks.setdefault(row["checker"], []).append(entry)
    document = {"status": _IETF_STATUS[snapshot["status"]]}
    if version is not None:
        document["version"] = str(version)
    if service_id is not None:
        document["serviceId"] = str(service_id)
    document["checks"] = checks
    return document


def check_reduce(passed, result):
    return passed and (result.get("passed") or not result.get("critical", True))


class CheckRunner:
    """Run checks and collect snapshots without a framework or request context."""

    def __init__(
        self,
        *,
        checkers=None,
        success_ttl=27,
        failed_ttl=9,
        cache_handler=None,
        cache=True,
        observers=(),
        log_on_failure=True,
        exception_handler=basic_exception_handler,
        details_password=None,
        timeout=DEFAULT_TIMEOUT,
        parallel=False,
        max_workers=None,
        failure_threshold=1,
        on_status_change=None,
    ):
        self.checkers = checkers or []
        if not isinstance(cache, bool):
            raise TypeError("cache must be a boolean")
        if not isinstance(parallel, bool):
            raise TypeError("parallel must be a boolean")
        if on_status_change is not None and not callable(on_status_change):
            raise TypeError("on_status_change must be callable")
        self.observers = tuple(observers)
        self.cache_enabled = cache
        self.cache = {}
        self.cache_handler = cache_handler
        self.success_ttl = float(success_ttl or 0)
        self.failed_ttl = float(failed_ttl or 0)
        self.log_on_failure = log_on_failure
        self.exception_handler = exception_handler
        self._details_password = self._validate_password(details_password)
        self.timeout = _validate_timeout(timeout)
        self.parallel = parallel
        self.max_workers = (
            None if max_workers is None else _validate_positive_int(max_workers, "max_workers")
        )
        self.failure_threshold = _validate_positive_int(failure_threshold, "failure_threshold")
        self.on_status_change = on_status_change
        self._options = {}
        self._consecutive_failures = {}
        self._last_status = {}
        self._failure_lock = threading.Lock()
        self._logger = lambda: logging.getLogger("healthcheck")

    @staticmethod
    def _validate_password(password):
        if password is None:
            return None
        if not isinstance(password, str) or not password.strip():
            raise ValueError("details_password must be a nonempty string")
        return password.encode("utf-8")

    @property
    def details_protected(self):
        return self._details_password is not None

    @property
    def details_authorized(self):
        return _authorized_check.get() is self

    @contextmanager
    def _authorization(self, authorized):
        token = _authorized_check.set(self if authorized else None)
        try:
            yield
        finally:
            _authorized_check.reset(token)

    def add_check(
        self, func, *, timeout=None, critical=True, failure_threshold=None, tags=(), group=None
    ):
        if not isinstance(critical, bool):
            raise TypeError("critical must be a boolean")
        if group is not None and (not isinstance(group, str) or not group.strip()):
            raise ValueError("group must be a nonempty string")
        tag_set = frozenset({tags} if isinstance(tags, str) else tags)
        options = _CheckOptions(
            timeout=_validate_timeout(timeout),
            critical=critical,
            failure_threshold=(
                None
                if failure_threshold is None
                else _validate_positive_int(failure_threshold, "failure_threshold")
            ),
            tags=tag_set,
            group=group,
        )
        self.checkers.append(func)
        self._options[func.__name__] = options

    def add_checks(
        self,
        funcs,
        *,
        timeout=None,
        critical=True,
        failure_threshold=None,
        tags=(),
        group=None,
    ):
        """Register multiple checks sharing the same runner options."""
        for func in funcs:
            self.add_check(
                func,
                timeout=timeout,
                critical=critical,
                failure_threshold=failure_threshold,
                tags=tags,
                group=group,
            )

    def load_checks(self, path):
        """Load declarative checks from a TOML or JSON file and register them."""
        from .checks import load_checks

        return load_checks(path, runner=self)

    def _options_for(self, checker):
        return self._options.get(checker.__name__, _CheckOptions())

    def _timeout_for(self, checker, options):
        if options.timeout is not None:
            return options.timeout
        own = getattr(checker, "_timeout", None)
        # A built-in check may outlast the default, never a limit the caller chose.
        if self.timeout == DEFAULT_TIMEOUT and own is not None:
            return max(self.timeout, own + _TIMEOUT_MARGIN)
        return self.timeout

    def _select_checkers(self, tags=None):
        if tags is None:
            return self.checkers
        wanted = {tags} if isinstance(tags, str) else set(tags)
        return [c for c in self.checkers if self._options_for(c).tags & wanted]

    def _cache_for_run(self):
        if not self.cache_enabled or self.details_authorized:
            return None
        return self.cache_handler() if self.cache_handler else self.cache

    def _cached(self, cache, key):
        if cache is None:
            return None
        result = cache.get(key)
        if result is None or result["expires"] < time.time():
            return None
        if self.details_protected and not self.details_authorized:
            return {**result, "output": "Password required"}
        return result

    def _results(self, tags=None):
        checkers = self._select_checkers(tags)
        cache = self._cache_for_run()
        results = [None] * len(checkers)
        pending = []
        for index, check in enumerate(checkers):
            cached = self._cached(cache, check.__name__)
            if cached is not None:
                results[index] = cached
            else:
                pending.append((index, check))
        if self.parallel and len(pending) > 1:
            with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                futures = [
                    (index, check, executor.submit(copy_context().run, self.run_check, check))
                    for index, check in pending
                ]
                for index, check, future in futures:
                    result = future.result()
                    if cache is not None:
                        cache[check.__name__] = result
                    results[index] = result
        else:
            for index, check in pending:
                result = self.run_check(check)
                if cache is not None:
                    cache[check.__name__] = result
                results[index] = result
        return sorted(results, key=_sort_key)

    async def _results_async(self, tags=None):
        checkers = self._select_checkers(tags)
        cache = await asyncio.to_thread(self._cache_for_run)
        results = [None] * len(checkers)
        pending = []
        for index, check in enumerate(checkers):
            cached = await asyncio.to_thread(self._cached, cache, check.__name__)
            if cached is not None:
                results[index] = cached
            else:
                pending.append((index, check))
        if self.parallel and len(pending) > 1:
            executed = await asyncio.gather(
                *(
                    self._run_async(check, self.success_ttl, self.log_on_failure)
                    for _, check in pending
                )
            )
            for (index, check), result in zip(pending, executed, strict=True):
                if cache is not None:
                    await asyncio.to_thread(cache.__setitem__, check.__name__, result)
                results[index] = result
        else:
            for index, check in pending:
                result = await self._run_async(check, self.success_ttl, self.log_on_failure)
                if cache is not None:
                    await asyncio.to_thread(cache.__setitem__, check.__name__, result)
                results[index] = result
        return sorted(results, key=_sort_key)

    def run(self, *, tags=None):
        """Return a JSON-ready snapshot, using cached results when available."""
        return format_results(self._results(tags=tags))

    async def run_async(self, *, tags=None):
        """Return a cached snapshot for a mix of sync and async checks."""
        return format_results(await self._results_async(tags=tags))

    def run_fresh(self, success_ttl=None, *, include_details=False, tags=None):
        """Bypass shared caching and logging. Keep trusted results private."""
        checkers = self._select_checkers(tags)
        ttl = self.success_ttl if success_ttl is None else float(success_ttl)
        with self._authorization(include_details):
            if self.parallel and len(checkers) > 1:
                with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                    futures = [
                        (
                            check.__name__,
                            executor.submit(
                                copy_context().run,
                                self._run_check,
                                check,
                                ttl,
                                False,
                                diagnostic=include_details,
                            ),
                        )
                        for check in checkers
                    ]
                    return {name: future.result() for name, future in futures}
            return {
                check.__name__: self._run_check(check, ttl, False, diagnostic=include_details)
                for check in checkers
            }

    async def run_fresh_async(self, success_ttl=None, *, include_details=False, tags=None):
        checkers = self._select_checkers(tags)
        ttl = self.success_ttl if success_ttl is None else float(success_ttl)
        with self._authorization(include_details):
            if self.parallel and len(checkers) > 1:
                executed = await asyncio.gather(
                    *(
                        self._run_async(check, ttl, False, diagnostic=include_details)
                        for check in checkers
                    )
                )
                return {
                    check.__name__: result
                    for check, result in zip(checkers, executed, strict=True)
                }
            return {
                check.__name__: await self._run_async(
                    check, ttl, False, diagnostic=include_details
                )
                for check in checkers
            }

    def run_check(self, checker):
        return self._run_check(checker, self.success_ttl, self.log_on_failure)

    def _exception(self, checker, exc, diagnostic, log_on_failure):
        if log_on_failure and not self.details_protected:
            self._logger().exception("Health check %s raised an exception", checker.__name__)
        if isinstance(exc, _RunnerTimeout):
            # This message is ours, so unlike other errors it cannot leak check details.
            if self.exception_handler is basic_exception_handler:
                return False, f"TimeoutError: {exc}" if diagnostic else str(exc)
            return self.exception_handler(checker, TimeoutError)
        if diagnostic and self.exception_handler is basic_exception_handler:
            return False, f"{type(exc).__name__}: {exc}"
        # Existing exception handlers receive the exception class.
        return self.exception_handler(checker, type(exc))

    def _call_sync(self, checker, timeout):
        if timeout is None:
            return checker()
        executor = ThreadPoolExecutor(max_workers=1)
        timed_out = False
        try:
            future = executor.submit(copy_context().run, checker)
            timed_out = not wait_for_futures([future], timeout=timeout).done
            if timed_out:
                raise _RunnerTimeout(timeout)
            return future.result()
        finally:
            executor.shutdown(wait=not timed_out, cancel_futures=timed_out)

    async def _call_async(self, checker, timeout):
        async def invoke():
            if inspect.iscoroutinefunction(checker):
                return await checker()
            value = await asyncio.to_thread(checker)
            if inspect.isawaitable(value):
                return await value
            return value

        if timeout is None:
            return await invoke()

        async def capture_own_timeout():
            try:
                return await invoke(), None
            except (TimeoutError, asyncio.TimeoutError) as exc:
                return None, exc

        try:
            value, error = await asyncio.wait_for(capture_own_timeout(), timeout=timeout)
        except (TimeoutError, asyncio.TimeoutError) as exc:
            raise _RunnerTimeout(timeout) from exc
        if error is not None:
            raise error
        return value

    def _run_check(self, checker, success_ttl, log_on_failure, *, diagnostic=False):
        start = time.perf_counter()
        options = self._options_for(checker)
        timeout = self._timeout_for(checker, options)
        try:
            value = self._call_sync(checker, timeout)
            if inspect.isawaitable(value):
                if inspect.iscoroutine(value):
                    value.close()
                raise TypeError("Async checks require run_async() or run_fresh_async()")
            passed, output = value
        except Exception as exc:
            passed, output = self._exception(checker, exc, diagnostic, log_on_failure)
        return self._result(
            checker, start, passed, output, success_ttl, log_on_failure, options
        )

    async def _run_async(self, checker, success_ttl, log_on_failure, *, diagnostic=False):
        start = time.perf_counter()
        options = self._options_for(checker)
        timeout = self._timeout_for(checker, options)
        try:
            passed, output = await self._call_async(checker, timeout)
        except Exception as exc:
            passed, output = self._exception(checker, exc, diagnostic, log_on_failure)
        return self._result(
            checker, start, passed, output, success_ttl, log_on_failure, options
        )

    def _apply_threshold(self, name, raw_passed, threshold):
        with self._failure_lock:
            if raw_passed:
                self._consecutive_failures[name] = 0
                return True, False
            count = self._consecutive_failures.get(name, 0) + 1
            self._consecutive_failures[name] = count
            if count < threshold:
                return True, True
            return False, False

    def _result(self, checker, start, passed, output, success_ttl, log_on_failure, options):
        elapsed = time.perf_counter() - start
        duration_ms = round(elapsed * 1000, 3)
        threshold = (
            self.failure_threshold
            if options.failure_threshold is None
            else options.failure_threshold
        )
        passed, dampened = self._apply_threshold(checker.__name__, bool(passed), threshold)
        status_label = "passed" if passed else ("failed" if options.critical else "degraded")
        previous_status = None
        if self.on_status_change is not None:
            with self._failure_lock:
                previous_status = self._last_status.get(checker.__name__)
                self._last_status[checker.__name__] = status_label
            if previous_status is not None and previous_status != status_label:
                try:
                    self.on_status_change(checker.__name__, previous_status, status_label)
                except Exception:
                    self._logger().warning(
                        "Health check status change callback failed for %s", checker.__name__
                    )
        for observer in self.observers:
            try:
                observer.record(checker.__name__, passed, elapsed)
            except Exception:
                self._logger().warning("Health check telemetry failed for %s", checker.__name__)
        if self.details_protected and not self.details_authorized:
            output = "Password required"
        if not passed and log_on_failure:
            if self.details_protected:
                self._logger().error("Health check %s failed", checker.__name__)
            else:
                self._logger().error(
                    "Health check %s failed with output %s", checker.__name__, output
                )

        timestamp = time.time()
        ttl = success_ttl if (passed and not dampened) else self.failed_ttl
        expires = timestamp + ttl if self.cache_enabled else timestamp
        result = {
            "checker": checker.__name__,
            "output": output,
            "passed": passed,
            "duration_ms": duration_ms,
            "timestamp": timestamp,
            "expire_at": str(datetime.fromtimestamp(expires)),
            "expires": expires,
        }
        if not options.critical:
            result["critical"] = False
        if options.tags:
            result["tags"] = sorted(options.tags)
        return result

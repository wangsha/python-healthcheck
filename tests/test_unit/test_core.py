import asyncio
import json
import socket
import subprocess
import sys
import threading
import time

import pytest

from healthcheck import CheckRunner, HealthCheck, check_reduce, format_results
from healthcheck.checks import http_check, https_redirect_check, load_checks
from healthcheck.probes import KubernetesProbes


def test_standalone_import_and_execution():
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            """
import sys
from healthcheck import CheckRunner
assert CheckRunner(checkers=[lambda: (True, "ok")]).run()["status"] == "success"
assert not {"flask", "werkzeug", "jinja2", "fastapi", "django"}.intersection(sys.modules)
""",
        ],
        check=True,
    )


def test_snapshot_cache_expiry_and_diagnostics():
    calls = []
    cache = {}

    def db():
        calls.append(1)
        return False, {"detail": "private"}

    def ping():
        return True, "ok"

    health = CheckRunner(
        checkers=[ping, db],
        cache_handler=lambda: cache,
        details_password="fixture",
        log_on_failure=False,
    )
    first = health.run()
    assert first["failed_checks"] == ["db"]
    assert first["results"][0]["checker"] == "db"
    assert "private" not in json.dumps([first, cache])
    health.run()
    assert len(calls) == 1
    cache["db"]["expires"] = 0
    health.run()
    assert len(calls) == 2
    private = health.run_fresh(include_details=True)
    assert private["db"]["output"] == {"detail": "private"}
    assert "private" not in json.dumps(cache)
    assert not health.details_authorized


def test_async_results_and_authorization_isolation():
    health = HealthCheck(details_password="fixture", log_on_failure=False)

    async def db():
        await asyncio.sleep(0)
        return True, health.details_authorized

    def sync():
        return True, health.details_authorized

    async def broken():
        raise ValueError("diagnostic")

    for check in (sync, db, broken):
        health.add_check(check)

    async def exercise():
        private, public = await asyncio.gather(
            health.run_fresh_async(include_details=True), health.run_async()
        )
        assert private["db"]["output"] is private["sync"]["output"] is True
        assert private["broken"]["output"] == "ValueError: diagnostic"
        assert format_results(private.values())["failed_checks"] == ["broken"]
        assert public["failed_checks"] == ["broken"]
        assert all(row["output"] == "Password required" for row in public["results"])
        assert not health.details_authorized

    asyncio.run(exercise())


def test_cancelled_check_propagates():
    async def cancelled():
        raise asyncio.CancelledError

    health = HealthCheck(checkers=[cancelled])
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(health.run_async())
    assert not health.cache


def test_disabled_cache_skips_provider_and_memory():
    calls = []

    def check():
        calls.append(1)
        return len(calls) % 2 == 0, len(calls)

    runner = CheckRunner(
        checkers=[check],
        cache=False,
        log_on_failure=False,
        cache_handler=lambda: pytest.fail("unexpected cache access"),
    )
    for index, run in enumerate(
        [
            runner.run,
            runner.run,
            lambda: asyncio.run(runner.run_async()),
            lambda: asyncio.run(runner.run_async()),
        ],
        1,
    ):
        row = run()["results"][0]
        assert row["output"] == index
        assert row["expires_in_seconds"] == 0
    assert runner.cache == {}


def test_runner_and_check_option_validation():
    for bad_timeout in (0, -1, True, "1"):
        with pytest.raises(ValueError):
            CheckRunner(timeout=bad_timeout)
    with pytest.raises(TypeError):
        CheckRunner(parallel="yes")
    for bad_int in (0, -2, False, "2"):
        with pytest.raises(ValueError):
            CheckRunner(max_workers=bad_int)
        with pytest.raises(ValueError):
            CheckRunner(failure_threshold=bad_int)
    runner = CheckRunner()
    with pytest.raises(TypeError):
        runner.add_check(lambda: (True, "ok"), critical="no")
    with pytest.raises(ValueError):
        runner.add_check(lambda: (True, "ok"), timeout=0)
    with pytest.raises(ValueError):
        runner.add_check(lambda: (True, "ok"), failure_threshold=0)
    with pytest.raises(ValueError):
        runner.add_check(lambda: (True, "ok"), group=" ")


def test_per_check_timeouts_sync_and_async():
    release = threading.Event()

    def slow_sync():
        release.wait(2)
        return True, "late"

    def fast_sync():
        return True, runner.details_authorized

    def broken_sync():
        raise ValueError("boom")

    async def slow_async():
        await asyncio.sleep(2)
        return True, "late"

    runner = CheckRunner(
        timeout=0.05,
        details_password="fixture",
        cache=False,
        log_on_failure=False,
    )
    runner.add_check(fast_sync, timeout=1.0)
    runner.add_check(slow_sync)
    runner.add_check(broken_sync)

    try:
        start = time.perf_counter()
        report = runner.run()
        assert time.perf_counter() - start < 1.0
        assert report["failed_checks"] == ["slow_sync", "broken_sync"]
        assert all(row["output"] == "Password required" for row in report["results"])

        private = runner.run_fresh(include_details=True)
        assert private["fast_sync"]["output"] is True
        assert "TimeoutError: Check timed out after 0.05s" == private["slow_sync"]["output"]
        assert private["broken_sync"]["output"] == "ValueError: boom"

        async_runner = CheckRunner(timeout=0.05, cache=False, log_on_failure=False)
        async_runner.add_check(slow_async)
        async_runner.add_check(slow_sync, timeout=0.05)

        async def exercise():
            t0 = time.perf_counter()
            res = await async_runner.run_fresh_async(include_details=True)
            assert time.perf_counter() - t0 < 1.0
            assert res["slow_async"]["passed"] is False
            assert "timed out" in res["slow_async"]["output"]
            assert res["slow_sync"]["passed"] is False
            assert "timed out" in res["slow_sync"]["output"]

        asyncio.run(exercise())
    finally:
        release.set()


def test_parallel_execution_sync_and_async_preserves_order_and_cache():
    barrier = threading.Barrier(2, timeout=2)
    calls = []

    def first():
        calls.append("first")
        barrier.wait()
        return True, runner.details_authorized

    def second():
        calls.append("second")
        barrier.wait()
        return False, "fail"

    runner = CheckRunner(
        parallel=True,
        max_workers=2,
        details_password="fixture",
        log_on_failure=False,
    )
    runner.add_check(first)
    runner.add_check(second)

    report = runner.run()
    assert [r["checker"] for r in report["results"]] == ["second", "first"]
    assert len(calls) == 2
    # Cached hit skips parallel execution
    assert [r["checker"] for r in runner.run()["results"]] == ["second", "first"]
    assert len(calls) == 2

    fresh = runner.run_fresh(include_details=True)
    assert list(fresh) == ["first", "second"]
    assert fresh["first"]["output"] is True
    assert fresh["second"]["output"] == "fail"

    async def exercise_async():
        ready = asyncio.Event()
        started = 0

        async def a_one():
            nonlocal started
            started += 1
            if started == 2:
                ready.set()
            await asyncio.wait_for(ready.wait(), timeout=2)
            return True, async_runner.details_authorized

        async def a_two():
            nonlocal started
            started += 1
            if started == 2:
                ready.set()
            await asyncio.wait_for(ready.wait(), timeout=2)
            return False, "err"

        async_runner = CheckRunner(
            parallel=True,
            details_password="fixture",
            log_on_failure=False,
        )
        async_runner.add_check(a_one)
        async_runner.add_check(a_two)

        snap = await async_runner.run_async()
        assert [r["checker"] for r in snap["results"]] == ["a_two", "a_one"]
        # Cached hit
        snap2 = await async_runner.run_async()
        assert [r["checker"] for r in snap2["results"]] == ["a_two", "a_one"]

        started = 0
        ready.clear()
        fresh_async = await async_runner.run_fresh_async(include_details=True)
        assert list(fresh_async) == ["a_one", "a_two"]
        assert fresh_async["a_one"]["output"] is True
        assert fresh_async["a_two"]["output"] == "err"

    asyncio.run(exercise_async())


def test_non_critical_degraded_checks_and_sorting():
    states = {"db": True, "cache": True}

    def db():
        return states["db"], "db-status"

    def optional_cache():
        return states["cache"], "cache-status"

    runner = CheckRunner(cache=False, log_on_failure=False)
    runner.add_check(db)
    runner.add_check(optional_cache, critical=False)

    ok = runner.run()
    assert ok["status"] == "success"
    assert ok["summary"]["degraded"] == 0
    assert ok["degraded_checks"] == []
    assert [r["checker"] for r in ok["results"]] == ["db", "optional_cache"]
    assert ok["results"][1]["critical"] is False
    assert "degraded" not in ok["results"][1]

    states["cache"] = False
    degraded = runner.run()
    assert degraded["status"] == "degraded"
    assert degraded["failed_checks"] == []
    assert degraded["degraded_checks"] == ["optional_cache"]
    assert degraded["summary"]["passed"] == 1
    assert degraded["summary"]["degraded"] == 1
    assert degraded["summary"]["failed"] == 0
    assert [r["checker"] for r in degraded["results"]] == ["optional_cache", "db"]
    assert degraded["results"][0]["degraded"] is True
    assert check_reduce(True, runner.run_fresh()["optional_cache"]) is True

    states["db"] = False
    failed = runner.run()
    assert failed["status"] == "failure"
    assert failed["failed_checks"] == ["db"]
    assert failed["degraded_checks"] == ["optional_cache"]
    assert [r["checker"] for r in failed["results"]] == ["db", "optional_cache"]
    assert check_reduce(True, runner.run_fresh()["db"]) is False


def test_consecutive_failure_threshold_and_recovery():
    outcomes = iter([False, False, False, True, False, False])

    def flaky():
        return next(outcomes), "detail"

    runner = CheckRunner(
        success_ttl=60,
        failed_ttl=5,
        failure_threshold=1,
        log_on_failure=False,
    )
    runner.add_check(flaky, failure_threshold=3)

    # Failure 1 & 2 are dampened to passed=True, cached with failed_ttl (5s, not 60s)
    first = runner.run()
    assert first["status"] == "success"
    assert first["failed_checks"] == []
    assert runner.cache["flaky"]["expires"] - runner.cache["flaky"]["timestamp"] == 5
    runner.cache["flaky"]["expires"] = 0

    second = runner.run()
    assert second["status"] == "success"
    runner.cache["flaky"]["expires"] = 0

    # Failure 3 crosses the threshold
    third = runner.run()
    assert third["status"] == "failure"
    assert third["failed_checks"] == ["flaky"]
    runner.cache["flaky"]["expires"] = 0

    # Recovery resets counter and uses success_ttl
    fourth = runner.run()
    assert fourth["status"] == "success"
    assert runner.cache["flaky"]["expires"] - runner.cache["flaky"]["timestamp"] == 60
    runner.cache["flaky"]["expires"] = 0

    # Next failure is dampened again because counter reset on recovery
    fifth = runner.run()
    assert fifth["status"] == "success"
    runner.cache["flaky"]["expires"] = 0
    sixth = asyncio.run(runner.run_async())
    assert sixth["status"] == "success"


def test_status_change_callback_and_tags():
    with pytest.raises(TypeError):
        CheckRunner(on_status_change="not-callable")

    transitions = []

    def on_change(name, previous, current):
        transitions.append((name, previous, current))
        if name == "broken_cb":
            raise RuntimeError("webhook failed")

    states = {"db": True, "cache": True, "broken_cb": True}

    def db():
        return states["db"], "ok"

    def cache():
        return states["cache"], "ok"

    def broken_cb():
        return states["broken_cb"], "ok"

    runner = CheckRunner(cache=False, on_status_change=on_change, log_on_failure=False)
    runner.add_check(db, tags=["db", "critical"])
    runner.add_check(cache, critical=False, tags="cache")
    runner.add_check(broken_cb, tags=["alerts"])

    # Initial run establishes baseline without firing transitions
    assert runner.run()["status"] == "success"
    assert transitions == []

    # Tag filtering works in sync, async, and fresh runs
    assert [r["checker"] for r in runner.run(tags="db")["results"]] == ["db"]
    assert [r["checker"] for r in asyncio.run(runner.run_async(tags=["cache"]))["results"]] == [
        "cache"
    ]
    assert list(runner.run_fresh(tags="db")) == ["db"]
    assert list(asyncio.run(runner.run_fresh_async(tags=["cache"]))) == ["cache"]

    # State changes fire transitions; callback errors are caught
    states["db"] = False
    states["cache"] = False
    states["broken_cb"] = False
    runner.run()
    assert transitions == [
        ("db", "passed", "failed"),
        ("cache", "passed", "degraded"),
        ("broken_cb", "passed", "failed"),
    ]

    # Recovery fires transition back to passed
    states["db"] = True
    runner.run(tags="db")
    assert transitions[-1] == ("db", "failed", "passed")


def test_runner_timeout_defaults_to_30_seconds_and_none_disables_it():
    threads = []

    def check():
        threads.append(threading.current_thread())
        return True, "ok"

    assert CheckRunner().timeout == 30.0
    assert HealthCheck().timeout == 30.0
    probes = KubernetesProbes(liveness=[check])
    assert probes.routes["livez"].timeout == 30.0
    probes = KubernetesProbes(liveness=[check], timeout=None)
    assert probes.routes["livez"].timeout is None

    CheckRunner(checkers=[check], cache=False).run()
    CheckRunner(checkers=[check], cache=False, timeout=None).run()
    unlimited = CheckRunner(checkers=[check], cache=False, timeout=None)
    assert asyncio.run(unlimited.run_async())["status"] == "success"
    assert threads[0] is not threading.current_thread()
    assert threads[1] is threading.current_thread()


def test_longer_builtin_timeout_extends_only_the_default(tmp_path):
    def limit(runner):
        check = runner.checkers[0]
        return runner._timeout_for(check, runner._options_for(check))

    slow = http_check("https://example.com", timeout=60)
    assert limit(CheckRunner(checkers=[slow])) == 61.0
    assert limit(CheckRunner(checkers=[https_redirect_check("example.com")])) == 31.0
    assert limit(CheckRunner(checkers=[http_check("https://example.com", timeout=5)])) == 30.0
    assert limit(CheckRunner(checkers=[lambda: (True, "ok")])) == 30.0
    assert limit(CheckRunner(checkers=[slow], timeout=2)) == 2.0
    assert limit(CheckRunner(checkers=[slow], timeout=None)) is None

    explicit = CheckRunner()
    explicit.add_check(slow, timeout=3)
    assert limit(explicit) == 3.0

    config = tmp_path / "checks.toml"
    config.write_text('[[checks]]\ntype = "tcp"\nhost = "localhost"\nport = 1\ntimeout = 60\n')
    configured = CheckRunner()
    load_checks(config, runner=configured)
    assert limit(configured) == 61.0


@pytest.mark.parametrize("use_async", [False, True])
def test_builtin_timeout_reports_its_own_details(monkeypatch, use_async):
    monkeypatch.setattr("healthcheck.core.DEFAULT_TIMEOUT", 0.05)
    with socket.create_server(("127.0.0.1", 0)) as server:
        url = f"http://127.0.0.1:{server.getsockname()[1]}/"
        runner = CheckRunner(
            checkers=[http_check(url, timeout=0.1)],
            cache=False,
            log_on_failure=False,
            timeout=0.05,
        )
        report = asyncio.run(runner.run_async()) if use_async else runner.run()
    result = report["results"][0]
    assert result["passed"] is False
    assert result["output"]["url"] == url


@pytest.mark.parametrize("use_async", [False, True])
def test_only_runner_timeouts_are_described(use_async):
    release = threading.Event()

    def slow():
        release.wait(2)
        return True, "late"

    def client():
        raise TimeoutError("private-host timed out")

    def outputs(**options):
        runner = CheckRunner(cache=False, log_on_failure=False, timeout=0.05, **options)
        runner.add_check(slow)
        runner.add_check(client, timeout=1)

        async def run():
            # Release the worker before asyncio.run() waits for its threads.
            report = await runner.run_async()
            release.set()
            return report

        report = asyncio.run(run()) if use_async else runner.run()
        release.set()
        release.clear()
        return {item["checker"]: item["output"] for item in report["results"]}

    shown = outputs()
    assert shown["slow"] == "Check timed out after 0.05s"
    assert shown["client"] == str(TimeoutError)

    received = []
    outputs(exception_handler=lambda _, kind: received.append(kind) or (False, "custom"))
    assert received == [TimeoutError, TimeoutError]

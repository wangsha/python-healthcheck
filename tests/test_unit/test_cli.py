from importlib.metadata import version
from unittest.mock import Mock, create_autospec

import pytest
from flask import Flask

from healthcheck import CheckRunner, cli
from healthcheck.checks import audit_domain, audit_host


def test_demo_server(monkeypatch, capsys):
    run = create_autospec(Flask.run)
    monkeypatch.setattr(Flask, "run", run)
    cli.main(["demo"])
    app = run.call_args.args[0]
    run.assert_called_once_with(
        app, host="127.0.0.1", port=8080, debug=False, use_reloader=False, load_dotenv=False
    )
    password = capsys.readouterr().out.splitlines()[1].split()[-1]
    client = app.test_client()
    for path in ("/", "/healthcheck", "/healthy"):
        assert client.post(path).status_code == 405
        assert client.get(path, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    response = client.get("/", follow_redirects=True)
    assert response.status_code == 500
    assert response.json["failed_checks"] == [
        "payment_gateway_check",
        "api_example_com_tls",
    ]
    assert response.json["degraded_checks"] == ["api_example_com_security_txt"]
    assert response.json["application"]["VERSION"] == version("python-healthcheck")
    assert b"Upstream request timed out" not in response.data
    unlocked = client.get(
        "/healthcheck", headers={"Accept": "text/html"}, auth=("healthcheck", password)
    )
    assert b"Upstream request timed out" in unlocked.data
    healthy = client.get("/healthy")
    assert healthy.status_code == 200
    assert healthy.json["summary"]["passed"] == 13


def test_demo_audits_mirror_the_real_suites():
    def registered(runner):
        return {
            check.__name__: (
                runner._options_for(check).critical,
                runner._options_for(check).tags,
            )
            for check in runner.checkers
        }

    demo, real = CheckRunner(), CheckRunner()
    cli.add_demo_checks(demo, healthy=True)
    audit_domain("api.example.com", runner=real)
    audit_host(runner=real)
    simulated = registered(demo)
    assert {name: simulated.get(name) for name in registered(real)} == registered(real)


def test_demo_blocks_writes_even_on_a_registered_route():
    app = cli.create_demo()

    @app.post("/write")
    def write():
        pytest.fail("the demo must reject writes before calling the handler")

    client = app.test_client()
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        response = client.open("/write", method=method)
        assert response.status_code == 405
        assert set(response.allow) == {"GET", "HEAD", "OPTIONS"}


def test_demo_browser_origins():
    client = cli.create_demo().test_client()
    for origin in ("null", "https://example.org", "http://localhost:9000"):
        assert client.get("/", headers={"Origin": origin}).status_code == 403
    assert client.get("/", headers={"Sec-Fetch-Site": "same-site"}).status_code == 403
    assert client.get("/", headers={"Origin": "http://localhost"}).status_code == 302
    assert client.head("/", headers={"Sec-Fetch-Site": "none"}).status_code == 302
    assert client.options("/").status_code == 200


def test_demo_bootstrap(monkeypatch, capsys):
    monkeypatch.setattr(cli, "find_spec", lambda name: None)
    monkeypatch.setattr(cli.shutil, "which", lambda name: None)
    with pytest.raises(SystemExit):
        cli.main(["demo", "--port", "65536"])
    assert "port must be" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cli.main(["demo"])
    assert "python-healthcheck[flask]" in capsys.readouterr().err

    monkeypatch.setattr(cli.shutil, "which", lambda name: "/bin/uv")
    execute = Mock()
    monkeypatch.setattr(cli.os, "execv", execute)
    cli.main(["demo", "--port", "9000"])
    execute.assert_called_once_with(
        "/bin/uv",
        [
            "/bin/uv",
            "tool",
            "run",
            "--isolated",
            "--from",
            f"python-healthcheck[flask]=={version('python-healthcheck')}",
            "python-healthcheck",
            "demo",
            "--port",
            "9000",
        ],
    )


def test_cli_check_subcommand(monkeypatch, capsys):
    import json

    monkeypatch.setattr(
        cli, "http_check", lambda *a, **kw: lambda: (True, {"status_code": 200})
    )
    monkeypatch.setattr(
        cli, "tls_certificate_check", lambda *a, **kw: lambda: (True, {"days_remaining": 30})
    )
    monkeypatch.setattr(cli, "tcp_check", lambda *a, **kw: lambda: (True, {"port": 5432}))
    monkeypatch.setattr(
        cli, "dns_check", lambda *a, **kw: lambda: (True, {"addresses": ["1.2.3.4"]})
    )

    rc = cli.main(
        [
            "check",
            "https://api.example.com/ok",
            "--keyword",
            "ok",
            "--tls-days",
            "14",
            "--tcp",
            "db.internal:5432",
            "--dns",
            "api.example.com",
        ]
    )
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "success"

    # Failure exits with 1
    monkeypatch.setattr(cli, "dns_check", lambda *a, **kw: lambda: (False, {"error": "NX"}))
    assert cli.main(["check", "--dns", "missing.example.com"]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "failure"

    # Validation errors
    with pytest.raises(SystemExit):
        cli.main(["check"])
    with pytest.raises(SystemExit):
        cli.main(["check", "--tcp", "invalid"])


def test_cli_check_config_file(tmp_path, capsys):
    import json

    cfg = tmp_path / "checks.toml"
    cfg.write_text(
        '[[checks]]\ntype = "disk"\nname = "root_disk"\npath = "."\nmin_free_percent = 0\n'
    )
    rc = cli.main(["check", "--config", str(cfg)])
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "success"
    assert report["results"][0]["checker"] == "root_disk"


def test_cli_audit_subcommand(monkeypatch, capsys):
    import json

    def fake_audit(domain, *, runner, **kwargs):
        runner.add_check(lambda: (True, "ok"))

        def warn():
            return False, "weak header"

        runner.add_check(warn, critical=False)
        return runner.checkers

    monkeypatch.setattr(cli, "audit_domain", fake_audit)
    assert cli.main(["audit", "example.com"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "degraded"

    # --strict exits 1 on degraded
    assert cli.main(["audit", "example.com", "--strict"]) == 1
    assert json.loads(capsys.readouterr().out)["degraded_checks"] == ["warn"]

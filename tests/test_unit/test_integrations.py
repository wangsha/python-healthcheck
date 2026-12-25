import asyncio
import base64
import threading

import pytest

from healthcheck import HealthCheck


def protected_health():
    return HealthCheck(
        failed_status=503,
        details_password="fixture",
        application=lambda: {"PROJECT": "Orders", "build": 42},
        failed_headers={"Content-Type": "application/json", "Vary": "Origin"},
        log_on_failure=False,
    )


def headers(html=False, password=None):
    values = {"Accept": "text/html" if html else "*/*"}
    if password:
        token = base64.b64encode(f"healthcheck:{password}".encode()).decode()
        values["Authorization"] = "Basic " + token
    return values


def verify(status, response_headers, body, html, password):
    assert status == 503
    assert ("private diagnostic" in body) == (password == "fixture")
    assert "no-store" in response_headers["Cache-Control"]
    assert {"Origin", "Accept", "Authorization"} <= set(response_headers["Vary"].split(", "))
    assert "Orders" in body
    if html:
        assert "text/html" in response_headers["Content-Type"]
        assert "Service health" in body
        assert "<script>unsafe" not in body
    else:
        import json

        result = json.loads(body)
        assert result["application"]["build"] == 42
        assert result["failed_checks"] == ["db"]
        assert result["results"][0]["checker"] == "db"


def test_fastapi_mixed_checks():
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    app = FastAPI()
    health = protected_health()
    health.init_app(app, "/healthcheck")
    calls = []
    main_thread = threading.get_ident()

    def ping():
        assert threading.get_ident() != main_thread
        return True, "ok"

    async def db():
        await asyncio.sleep(0)
        calls.append(health.details_authorized)
        return False, "private diagnostic <script>unsafe</script>"

    health.add_check(ping)
    health.add_check(db)

    async def exercise():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            for html in (True, False):
                for password in (None, "wrong", "fixture", None):
                    response = await client.get("/healthcheck", headers=headers(html, password))
                    verify(
                        response.status_code, response.headers, response.text, html, password
                    )
            assert (await client.post("/healthcheck")).status_code == 405

    asyncio.run(exercise())
    assert calls == [False, True, True]


def test_django_url_and_cache():
    import django
    from django.conf import settings

    if not settings.configured:
        settings.configure(SECRET_KEY="test-only", ALLOWED_HOSTS=["testserver"])
        django.setup()
    from types import ModuleType

    from django.test import Client, override_settings
    from django.urls import path

    health = protected_health()
    calls = []

    def db():
        calls.append(health.details_authorized)
        return False, "private diagnostic <script>unsafe</script>"

    health.add_check(db)
    urls = ModuleType("test_urls")
    urls.urlpatterns = [path("healthcheck", health.as_django_view())]
    with override_settings(ROOT_URLCONF=urls):
        client = Client()
        for html in (False, True):
            for password in (None, "wrong", "fixture", None):
                response = client.get("/healthcheck", headers=headers(html, password))
                verify(
                    response.status_code,
                    response.headers,
                    response.content.decode(),
                    html,
                    password,
                )
        assert client.post("/healthcheck").status_code == 405
    assert calls == [False, True, True]


@pytest.mark.parametrize("framework", ["fastapi", "django"])
def test_default_success(framework):
    if framework == "fastapi":
        from fastapi import FastAPI
        from httpx import ASGITransport, AsyncClient

        app = FastAPI()
        HealthCheck(app, "/h")

        async def request():
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                return await client.get("/h")

        response = asyncio.run(request())
    else:
        from django.conf import settings

        if not settings.configured:
            settings.configure(SECRET_KEY="test-only", ALLOWED_HOSTS=["testserver"])
            import django

            django.setup()
        from django.test import RequestFactory

        response = HealthCheck().as_django_view()(RequestFactory().get("/h"))
    assert response.status_code == 200
    assert response.headers["Content-Type"] == "application/json"


@pytest.mark.parametrize("framework", ["flask", "fastapi", "django"])
def test_subdomain_before_checks(framework):
    calls = []

    def ping():
        calls.append(1)
        return True, len(calls)

    health = HealthCheck(subdomain="status.example.com", cache=False, checkers=[ping])
    hosts = [
        "example.com",
        "status.example.com.evil.test",
        "STATUS.example.com:8000",
        "status.example.com",
    ]
    if framework == "flask":
        from flask import Flask

        app = Flask(__name__)
        health.init_app(app, "/h")
        client = app.test_client()
        responses = [client.get("/h", headers={"Host": host}) for host in hosts]
    elif framework == "fastapi":
        from fastapi import FastAPI
        from httpx import ASGITransport, AsyncClient

        app = FastAPI()
        health.init_app(app, "/h")

        async def exercise():
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                return [await client.get("/h", headers={"Host": host}) for host in hosts]

        responses = asyncio.run(exercise())
    else:
        import django
        from django.conf import settings
        from django.test import RequestFactory, override_settings

        if not settings.configured:
            settings.configure(SECRET_KEY="test-only")
            django.setup()
        view = health.as_django_view()
        with override_settings(ALLOWED_HOSTS=[".example.com", "status.example.com.evil.test"]):
            responses = [view(RequestFactory().get("/h", HTTP_HOST=host)) for host in hosts]
    assert [r.status_code for r in responses] == [404, 404, 200, 200]
    assert all("no-store" in r.headers["Cache-Control"] for r in responses[2:])
    assert len(calls) == 2
    assert not health.cache


@pytest.mark.parametrize("name", ["status", "status.example.com"])
def test_native_flask_subdomain(name):
    from flask import Flask

    app = Flask(__name__, subdomain_matching=True)
    app.config["SERVER_NAME"] = "example.com"
    HealthCheck(app, "/health", subdomain=name)
    client = app.test_client()
    assert client.get("/health", base_url="https://status.example.com").status_code == 200
    assert client.get("/health", base_url="https://example.com").status_code == 404


@pytest.mark.parametrize(
    ("accept", "html"),
    [
        ("", False),
        ("*/*", False),
        ("text/html, */*;q=0.8", True),
        ("application/json;q=0.9, text/html;q=0.8", False),
        ("text/html;q=0.5, application/json;q=0.5", False),
        ("text/*;q=0.9, application/json;q=0.8", True),
        ("text/html;q=0, */*", False),
        ("text/html;q=bad", False),
        ("text/html;level=1", False),
        ("application/*, text/html", True),
    ],
)
def test_negotiation_matches_flask(accept, html):
    from flask import Flask

    from healthcheck.integrations import _prefers_html

    app = Flask(__name__)
    HealthCheck(app, "/h")
    response = app.test_client().get("/h", headers={"Accept": accept})
    assert (response.mimetype == "text/html") is html
    assert _prefers_html(accept) is html


def test_fastapi_authentication_and_vary_headers():
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    app = FastAPI()
    HealthCheck(
        app,
        "/h",
        details_password="café:42",
        checkers=[lambda: (True, "private diagnostic")],
        success_headers=lambda: [
            ("Content-Type", "application/json"),
            ("vary", "Origin"),
            ("Vary", "Accept"),
        ],
    )

    async def exercise():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            for authorization in (
                "Bearer token",
                "Basic !!!",
                "Basic YmFk",
                "Basic " + base64.b64encode("wrong:café:42".encode()).decode(),
            ):
                response = await client.get("/h", headers={"Authorization": authorization})
                assert "private diagnostic" not in response.text
            response = await client.get("/h", headers=headers(password="café:42"))
            assert response.json()["results"][0]["output"] == "private diagnostic"
            assert response.headers["vary"] == "Origin, Accept, Authorization"
            assert "private diagnostic" not in (await client.get("/h")).text

    asyncio.run(exercise())


@pytest.mark.parametrize("framework", ["flask", "fastapi", "django"])
def test_degraded_http_status_and_dashboard(framework):
    health = HealthCheck(
        degraded_status=207,
        details_password="fixture",
        log_on_failure=False,
    )
    health.add_check(lambda: (True, "ok"))

    def optional_cache():
        return False, "cache miss <script>bad</script>"

    health.add_check(optional_cache, critical=False, tags=["cache", "<script>t"], group="Cache")

    if framework == "flask":
        from flask import Flask

        app = Flask(__name__)
        health.init_app(app, "/h")
        client = app.test_client()
        json_res = client.get("/h")
        html_res = client.get("/h", headers=headers(html=True))
        unlocked_res = client.get("/h", headers=headers(html=True, password="fixture"))
        j_status, j_body = json_res.status_code, json_res.get_json()
        h_status, h_body = html_res.status_code, html_res.data.decode()
        u_body = unlocked_res.data.decode()
    elif framework == "fastapi":
        from fastapi import FastAPI
        from httpx import ASGITransport, AsyncClient

        app = FastAPI()
        health.init_app(app, "/h")

        async def fetch():
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                r1 = await client.get("/h")
                r2 = await client.get("/h", headers=headers(html=True))
                r3 = await client.get("/h", headers=headers(html=True, password="fixture"))
                return r1.status_code, r1.json(), r2.status_code, r2.text, r3.text

        j_status, j_body, h_status, h_body, u_body = asyncio.run(fetch())
    else:
        import json

        from django.conf import settings
        from django.test import RequestFactory

        if not settings.configured:
            import django

            settings.configure(SECRET_KEY="test-only", ALLOWED_HOSTS=["testserver"])
            django.setup()
        view = health.as_django_view()
        rf = RequestFactory()
        r1 = view(rf.get("/h"))
        r2 = view(rf.get("/h", headers=headers(html=True)))
        r3 = view(rf.get("/h", headers=headers(html=True, password="fixture")))
        j_status, j_body = r1.status_code, json.loads(r1.content)
        h_status, h_body = r2.status_code, r2.content.decode()
        u_body = r3.content.decode()

    assert j_status == 207
    assert j_body["status"] == "degraded"
    assert j_body["degraded_checks"] == ["optional_cache"]
    assert j_body["results"][0]["tags"] == ["<script>t", "cache"]
    assert j_body["results"][0]["group"] == "Cache"
    assert j_body["results"][0]["output"] == "Password required"
    assert h_status == 207
    assert "Degraded" in h_body
    assert "<h3>Cache</h3>" in h_body
    assert 'id="tag-filters"' in h_body
    assert "&lt;script&gt;t" in h_body
    assert "<script>t" not in h_body
    assert '<span class="degraded">&#34;degraded&#34;</span>' in h_body
    assert "cache miss" not in h_body
    assert "cache miss &lt;script&gt;bad&lt;/script&gt;" in u_body
    assert "<script>bad" not in u_body


@pytest.mark.parametrize("framework", ["flask", "fastapi", "django"])
def test_ietf_health_json_representation(framework):
    health = HealthCheck(
        details_password="fixture",
        application=lambda: {"PROJECT": "orders", "VERSION": "1.6.0"},
        log_on_failure=False,
    )
    health.add_check(lambda: (True, "ok"))

    def optional_cache():
        return False, "private"

    health.add_check(optional_cache, critical=False, tags=["cache", "<script>t"], group="Cache")
    ietf_headers = {"Accept": "application/health+json"}

    if framework == "flask":
        from flask import Flask

        app = Flask(__name__)
        health.init_app(app, "/h")
        res = app.test_client().get("/h", headers=ietf_headers)
        status, ctype, body = res.status_code, res.headers["Content-Type"], res.get_json()
    elif framework == "fastapi":
        from fastapi import FastAPI
        from httpx import ASGITransport, AsyncClient

        app = FastAPI()
        health.init_app(app, "/h")

        async def fetch():
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                r = await client.get("/h", headers=ietf_headers)
                return r.status_code, r.headers["content-type"], r.json()

        status, ctype, body = asyncio.run(fetch())
    else:
        import json

        from django.conf import settings
        from django.test import RequestFactory

        if not settings.configured:
            import django

            settings.configure(SECRET_KEY="test-only", ALLOWED_HOSTS=["testserver"])
            django.setup()
        r = health.as_django_view()(RequestFactory().get("/h", headers=ietf_headers))
        status, ctype, body = r.status_code, r.headers["Content-Type"], json.loads(r.content)

    assert status == 200
    assert ctype == "application/health+json"
    assert body["status"] == "warn"
    assert body["version"] == "1.6.0"
    assert body["serviceId"] == "orders"
    assert body["checks"]["optional_cache"][0]["status"] == "warn"
    assert body["checks"]["optional_cache"][0]["output"] == "Password required"

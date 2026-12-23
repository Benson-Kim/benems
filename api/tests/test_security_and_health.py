from __future__ import annotations

import logging

import pytest
from django.core.cache import cache
from django.test import Client, override_settings
from django.urls import Resolver404, resolve

from apps.platform.http.request_id import RequestIdLogFilter, current_request_id


def test_health_endpoint_returns_ok_with_csp_header() -> None:
    client = Client()
    response = client.get("/health/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    csp = response.headers.get("Content-Security-Policy", "")
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "object-src 'none'" in csp
    assert "style-src-attr 'unsafe-inline'" in csp
    assert response.headers["Cache-Control"] == "no-store, private"
    assert response.headers["Pragma"] == "no-cache"


def test_health_live_is_ok_without_touching_dependencies() -> None:
    response = Client().get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["Cache-Control"] == "no-store, private"


@pytest.mark.django_db
def test_health_ready_checks_database_and_cache() -> None:
    response = Client().get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok", "cache": "ok"}}
    assert response.headers["Cache-Control"] == "no-store, private"


@pytest.mark.django_db
def test_health_ready_returns_503_when_the_cache_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken_set(*_args: object, **_kwargs: object) -> None:
        raise ConnectionError("cache down")

    monkeypatch.setattr(cache, "set", broken_set)
    response = Client().get("/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"] == {"database": "ok", "cache": "fail"}


@pytest.mark.parametrize("path", ["/health/", "/health/live", "/health/ready"])
def test_health_endpoints_reject_unsafe_methods(path: str) -> None:
    response = Client().post(path)
    assert response.status_code == 405


@override_settings(
    CONTENT_SECURITY_POLICY={
        "default-src": ("'self'",),
        "upgrade-insecure-requests": (),
    }
)
def test_csp_middleware_emits_valueless_directives_and_respects_overrides() -> None:
    client = Client()
    response = client.get("/health/")
    assert response.headers["Content-Security-Policy"] == "default-src 'self'; upgrade-insecure-requests"


def test_security_headers_are_set() -> None:
    response = Client().get("/health/")
    permissions = response.headers["Permissions-Policy"]
    assert "camera=()" in permissions
    assert "publickey-credentials-get=(self)" in permissions
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Cross-Origin-Resource-Policy"] == "same-origin"


def test_request_id_is_generated_when_missing_or_malformed() -> None:
    client = Client()
    generated = client.get("/health/").headers["X-Request-Id"]
    assert len(generated) == 32
    malformed = client.get("/health/", HTTP_X_REQUEST_ID="bad id; drop").headers["X-Request-Id"]
    assert malformed != "bad id; drop"
    assert len(malformed) == 32


def test_well_formed_request_id_is_echoed() -> None:
    response = Client().get("/health/", HTTP_X_REQUEST_ID="trace-1234_abcd")
    assert response.headers["X-Request-Id"] == "trace-1234_abcd"


def test_only_the_browser_client_is_mounted() -> None:
    assert resolve("/api/v1/auth/login").url_name == "login"
    assert resolve("/api/v1/auth/session").url_name is not None
    for path in ("/app/v1/auth/login", "/api/app/v1/auth/login", "/_allauth/app/v1/auth/login"):
        with pytest.raises(Resolver404):
            resolve(path)


@pytest.mark.django_db
def test_headless_login_requires_a_csrf_token() -> None:
    client = Client(enforce_csrf_checks=True)
    response = client.post(
        "/api/v1/auth/login",
        data={"email": "nobody@app.invalid", "password": "x" * 16},
        content_type="application/json",
    )
    assert response.status_code == 403
    body = response.json()
    assert body["error"]["code"] == "csrf_failed"
    assert body["request_id"] == response.headers["X-Request-Id"]


@pytest.mark.django_db
def test_headless_config_reports_signup_closed() -> None:
    response = Client().get("/api/v1/config")
    assert response.status_code == 200
    account = response.json()["data"]["account"]
    assert account["is_open_for_signup"] is False
    assert account["login_methods"] == ["email"]
    assert response.headers["Cache-Control"] == "no-store, private"


def test_request_id_reaches_log_records() -> None:
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "msg", None, None)
    token = current_request_id.set("trace-1234_abcd")
    try:
        RequestIdLogFilter().filter(record)
    finally:
        current_request_id.reset(token)
    assert getattr(record, "request_id", None) == "trace-1234_abcd"

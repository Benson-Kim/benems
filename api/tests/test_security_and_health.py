from __future__ import annotations

import json
import logging

import pytest
from django.core.cache import cache
from django.http import HttpResponseBase
from django.test import Client, override_settings
from django.urls import Resolver404, resolve

from apps.platform.http.log_format import JsonLogFormatter
from apps.platform.http.request_id import RequestIdLogFilter, current_request_id

EXPECTED_POLICY = (
    "default-src 'self'; script-src 'self'; worker-src 'self'; media-src 'self' blob:; img-src 'self' blob:; "
    "font-src 'self'; style-src 'self'; style-src-attr 'none'; "
    "connect-src 'self' wss://rtc.localhost https://rtc.localhost; frame-src 'none'; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'self'; object-src 'none'; require-trusted-types-for 'script'; "
    "trusted-types benems-ui"
)
PASSKEYS = {"publickey-credentials-create": "(self)", "publickey-credentials-get": "(self)"}
DEVICES = ("camera", "microphone", "display-capture", "autoplay")


def _permissions(response: HttpResponseBase) -> dict[str, str]:
    return dict(item.split("=", 1) for item in response.headers["Permissions-Policy"].split(", "))


def test_health_endpoint_returns_ok_with_csp_header() -> None:
    client = Client()
    response = client.get("/health/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["Content-Security-Policy"] == EXPECTED_POLICY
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
    def broken_get(*_args: object, **_kwargs: object) -> None:
        raise ConnectionError("cache down")

    monkeypatch.setattr(cache, "get", broken_get)
    response = Client().get("/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"] == {"database": "ok", "cache": "fail"}
    assert int(response.headers["Retry-After"]) > 0


@pytest.mark.parametrize("path", ["/health/", "/health/live", "/health/ready"])
@pytest.mark.parametrize("method", ["POST", "HEAD", "OPTIONS"])
def test_health_endpoints_answer_only_get(path: str, method: str) -> None:
    response = Client().generic(method, path)
    assert (response.status_code, response.headers["Allow"]) == (405, "GET")
    if method != "HEAD":
        assert response.json()["error"]["code"] == "method_not_allowed"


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
    permissions = _permissions(response)
    assert {name for name, allowed in permissions.items() if allowed != "()"} == set(PASSKEYS)
    assert permissions == permissions | PASSKEYS | dict.fromkeys(DEVICES, "()")
    assert response.headers["Cross-Origin-Opener-Policy"] == "same-origin"
    assert response.headers["Cross-Origin-Embedder-Policy"] == "credentialless"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Cross-Origin-Resource-Policy"] == "same-origin"


@pytest.mark.parametrize(
    ("path", "destination", "allowed"),
    [
        ("/calls/0b1c", "document", "(self)"),
        ("/calls/0b1c", "iframe", "()"),
        ("/calls/0b1c", "empty", "()"),
        ("/calls/0b1c", None, "()"),
        ("/calls", "document", "()"),
        ("/callsign/", "document", "()"),
        ("/api/v1/calls/", "document", "()"),
    ],
)
def test_only_a_page_opened_for_a_call_may_use_the_camera(path: str, destination: str | None, allowed: str) -> None:
    headers = {} if destination is None else {"Sec-Fetch-Dest": destination}
    permissions = _permissions(Client().get(path, headers=headers))
    assert permissions == permissions | PASSKEYS | dict.fromkeys(DEVICES, allowed)


@pytest.mark.parametrize("path", ["/", "/calls/0b1c", "/nowhere", "/api/nowhere"])
def test_no_page_is_ever_stored(path: str) -> None:
    response = Client().get(path)
    assert (response.headers["Cache-Control"], response.headers["Pragma"]) == ("no-store, private", "no-cache")
    assert response.headers["Content-Security-Policy"] == EXPECTED_POLICY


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
    for path in ("/app/v1/auth/login", "/_allauth/app/v1/auth/login"):
        with pytest.raises(Resolver404):
            resolve(path)
    assert resolve("/api/app/v1/auth/login").url_name == "api-not-found"


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/auth/signup",
        "/api/v1/auth/code/confirm",
        "/api/v1/auth/phone/verify",
        "/api/v1/auth/email/verify",
        "/api/v1/account/email",
        "/api/v1/account/phone",
        "/api",
        "/api/v2/me",
    ],
)
def test_unused_and_unknown_api_paths_get_the_json_404(path: str) -> None:
    assert resolve(path).url_name == "api-not-found"


@pytest.mark.django_db
def test_login_requires_a_csrf_token() -> None:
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
def test_sign_in_options_report_signup_closed() -> None:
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


def test_log_lines_are_json_with_the_request_id_and_extra_fields() -> None:
    record = logging.makeLogRecord(
        {"name": "apps.identity", "levelname": "WARNING", "msg": "Authorization refused %s", "args": ("now",)}
    )
    record.request_id = "req-12345678"
    record.policy_id = "pol.access.grant.v1:role-denied"
    line = json.loads(JsonLogFormatter().format(record))
    assert line["message"] == "Authorization refused now"
    assert line["request_id"] == "req-12345678"
    assert line["policy_id"] == "pol.access.grant.v1:role-denied"
    assert line["level"] == "WARNING"
    assert "args" not in line

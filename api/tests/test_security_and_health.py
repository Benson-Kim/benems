from __future__ import annotations

from django.test import Client, override_settings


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
    cache_control = response.headers.get("Cache-Control", "")
    assert "no-store" in cache_control or "no-cache" in cache_control


def test_health_endpoint_rejects_unsafe_methods() -> None:
    client = Client()
    response = client.post("/health/")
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

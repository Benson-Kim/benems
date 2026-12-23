from __future__ import annotations

from allauth.headless.constants import Client
from allauth.headless.urls import build_urlpatterns
from django.urls import URLPattern, URLResolver, include, path, re_path

from apps.identity.api.routing import route_patterns
from apps.platform.http.errors import api_not_found
from apps.platform.http.health import health_live, health_ready
from config.routes import api_routes

# Authentication routes for the browser client only (session cookie and CSRF). The token-based "app"
# client is never mounted, and of the browser routes only these are served: accounts come from
# invitations, so there is no signup, phone, login-by-code or self-service email change.
AUTH_ROUTES = frozenset(
    {
        "v1/config",
        "v1/auth/session",
        "v1/auth/login",
        "v1/auth/reauthenticate",
        "v1/auth/password/request",
        "v1/auth/password/reset",
        "v1/auth/2fa/authenticate",
        "v1/auth/2fa/reauthenticate",
        "v1/auth/webauthn/authenticate",
        "v1/auth/webauthn/reauthenticate",
        "v1/auth/webauthn/login",
        "v1/account/password/change",
        "v1/account/authenticators",
        "v1/account/authenticators/totp",
        "v1/account/authenticators/recovery-codes",
        "v1/account/authenticators/webauthn",
    }
)


def _allowed(patterns: list[URLPattern | URLResolver], prefix: str = "") -> list[URLPattern | URLResolver]:
    kept: list[URLPattern | URLResolver] = []
    for pattern in patterns:
        route = prefix + str(pattern.pattern)
        if isinstance(pattern, URLResolver):
            children = _allowed(list(pattern.url_patterns), route)
            if children:
                pattern.url_patterns[:] = children
                kept.append(pattern)
        elif route in AUTH_ROUTES:
            kept.append(pattern)
    return kept


auth_urlpatterns = _allowed(build_urlpatterns(Client.BROWSER))

urlpatterns: list[URLPattern | URLResolver] = [
    path("health/", health_live, name="health-check"),
    path("health/live", health_live, name="health-live"),
    path("health/ready", health_ready, name="health-ready"),
    path("api/", include((auth_urlpatterns, "headless"), namespace="headless")),
    path("api/v1/", include((route_patterns(api_routes()), "api"), namespace="api")),
    # Last: any other path under /api gets the JSON error envelope.
    re_path(r"^api(?:/(?P<rest>.*))?$", api_not_found, name="api-not-found"),
]

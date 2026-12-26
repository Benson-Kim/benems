from __future__ import annotations

from allauth.headless.constants import Client
from allauth.headless.urls import build_urlpatterns
from django.urls import URLPattern, URLResolver, include, path, re_path

from apps.identity.api.auth_openapi import AUTH_OPERATIONS
from apps.identity.api.auth_routes import AUTH_ROUTES, protect
from apps.identity.api.routing import route_patterns
from apps.identity.http.compartment import own_account_only
from apps.platform.http.errors import api_not_found
from apps.platform.http.health import health_live, health_ready
from config.routes import api_routes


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
            view = AUTH_ROUTES[route].view or pattern.callback
            pattern.callback = own_account_only(protect(AUTH_ROUTES[route], view, AUTH_OPERATIONS[route]))
            kept.append(pattern)
    return kept


handler400 = handler403 = handler404 = "apps.platform.http.errors.refused"
handler500 = "apps.platform.http.errors.failed"

auth_urlpatterns = _allowed(build_urlpatterns(Client.BROWSER))

urlpatterns: list[URLPattern | URLResolver] = [
    path("health/", health_live, name="health-check"),
    path("health/live", health_live, name="health-live"),
    path("health/ready", health_ready, name="health-ready"),
    path("api/", include((auth_urlpatterns, "headless"), namespace="headless")),
    path("api/v1/", include((route_patterns(api_routes()), "api"), namespace="api")),
    # Last: any other path under /api gets the JSON error envelope.
    re_path(r"^api(?:/(?P<rest>.*))?$", own_account_only(api_not_found), name="api-not-found"),
]

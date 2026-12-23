from __future__ import annotations

from allauth.headless.constants import Client
from allauth.headless.urls import build_urlpatterns
from django.urls import URLPattern, URLResolver, include, path

from apps.platform.http.health import health_live, health_ready

# allauth's headless routes for the browser client only (session cookie + CSRF). build_urlpatterns
# returns them under "v1/", so this serves /api/v1/auth/..., /api/v1/account/... and /api/v1/config.
# The "app" client is never mounted: its token routes are CSRF-exempt.
auth_urlpatterns = build_urlpatterns(Client.BROWSER)

urlpatterns: list[URLPattern | URLResolver] = [
    path("health/", health_live, name="health-check"),
    path("health/live", health_live, name="health-live"),
    path("health/ready", health_ready, name="health-ready"),
    path("api/", include((auth_urlpatterns, "headless"), namespace="headless")),
]

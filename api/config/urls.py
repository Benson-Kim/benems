from __future__ import annotations

from django.http import HttpRequest, JsonResponse
from django.urls import URLPattern, URLResolver, path
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET


@never_cache
@require_GET
def health_check(_request: HttpRequest) -> JsonResponse:
    """Lightweight liveness probe exempted from HTTPS redirect for ALB/container health checks."""
    return JsonResponse({"status": "ok"})


urlpatterns: list[URLPattern | URLResolver] = [
    path("health/", health_check, name="health-check"),
]

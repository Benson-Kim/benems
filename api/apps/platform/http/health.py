"""Liveness and readiness probes, exempt from the HTTPS redirect so the load balancer can reach them."""

from __future__ import annotations

import logging
import uuid

from django.core.cache import cache
from django.db import connection
from django.http import HttpRequest, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

logger = logging.getLogger(__name__)


@never_cache
@require_GET
def health_live(_request: HttpRequest) -> JsonResponse:
    """The process is up and serving requests. Touches no dependencies."""
    return JsonResponse({"status": "ok"})


def _database_ok() -> bool:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            row = cursor.fetchone()
        return row is not None and row[0] == 1
    except Exception:
        logger.exception("Readiness check: database unavailable")
        return False


def _cache_ok() -> bool:
    probe_key = f"health:ready:{uuid.uuid4().hex}"
    try:
        cache.set(probe_key, "1", timeout=10)
        ok = bool(cache.get(probe_key) == "1")
        cache.delete(probe_key)
        return ok
    except Exception:
        logger.exception("Readiness check: cache unavailable")
        return False


@never_cache
@require_GET
def health_ready(_request: HttpRequest) -> JsonResponse:
    """The database and the shared cache both answer; 503 tells the load balancer to hold traffic."""
    checks = {"database": _database_ok(), "cache": _cache_ok()}
    ready = all(checks.values())
    return JsonResponse(
        {"status": "ok" if ready else "unavailable", "checks": {k: "ok" if v else "fail" for k, v in checks.items()}},
        status=200 if ready else 503,
    )

"""Liveness and readiness probes, exempt from the HTTPS redirect so the load balancer can reach them."""

from __future__ import annotations

import logging
import time

from django.core.cache import caches
from django.db import connection
from django.http import HttpRequest, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.platform.services.shared_cache import SharedCache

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
    """Read only: a probe that wrote would grow the shared table on every load balancer check."""
    try:
        if isinstance(caches["default"], SharedCache):
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1 FROM platform_cache LIMIT 1")
        else:
            caches["default"].get("health:ready")
        return True
    except Exception:
        logger.exception("Readiness check: cache unavailable")
        return False


# Anyone can call the probe, so one worker asks its dependencies at most once in this many seconds.
READINESS_MEMO_SECONDS = 2.0


class _Readiness:
    def __init__(self) -> None:
        self._checked_at = 0.0
        self._checks: dict[str, bool] | None = None

    def checks(self) -> dict[str, bool]:
        now = time.monotonic()
        if self._checks is None or now - self._checked_at >= READINESS_MEMO_SECONDS:
            self._checks = {"database": _database_ok(), "cache": _cache_ok()}
            self._checked_at = now
        return self._checks

    def forget(self) -> None:
        self._checks = None


readiness = _Readiness()


@never_cache
@require_GET
def health_ready(_request: HttpRequest) -> JsonResponse:
    """The database and the shared cache both answer; 503 tells the load balancer to hold traffic."""
    checks = readiness.checks()
    ready = all(checks.values())
    return JsonResponse(
        {"status": "ok" if ready else "unavailable", "checks": {k: "ok" if v else "fail" for k, v in checks.items()}},
        status=200 if ready else 503,
    )

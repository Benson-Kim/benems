"""JSON error responses shared by the middleware, the CSRF failure view and API views."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from django.http import HttpRequest, JsonResponse


def json_error_response(
    status: int,
    code: str,
    message: str,
    *,
    request: HttpRequest | None = None,
    details: Mapping[str, Any] | None = None,
) -> JsonResponse:
    error: dict[str, Any] = {"code": code, "message": message}
    if details:
        error["details"] = dict(details)
    body: dict[str, Any] = {"status": status, "error": error}
    request_id = getattr(request, "request_id", "") if request is not None else ""
    if request_id:
        body["request_id"] = request_id
    return JsonResponse(body, status=status)


UNAVAILABLE_RETRY_AFTER_SECONDS = 5


def unavailable_response(request: HttpRequest | None = None) -> JsonResponse:
    """A 503 the client may retry; idempotent writes carry an Idempotency-Key, so a retry is safe."""
    response = json_error_response(
        503, "service_unavailable", "The service is briefly unavailable. Try again shortly.", request=request
    )
    response["Retry-After"] = str(UNAVAILABLE_RETRY_AFTER_SECONDS)
    return response


def csrf_failure(request: HttpRequest, reason: str = "") -> JsonResponse:
    """A JSON 403 for a failed CSRF check. The failure reason is not sent to the client."""
    return json_error_response(
        403,
        "csrf_failed",
        "The request was refused because its CSRF token was missing or invalid. Reload the page and try again.",
        request=request,
    )


def api_not_found(request: HttpRequest, rest: str = "") -> JsonResponse:
    """Catch-all for unknown /api/v1/ paths, so the client always gets the JSON error envelope."""
    return json_error_response(404, "not_found", "No API endpoint matches this path.", request=request)

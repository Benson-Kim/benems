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


def csrf_failure(request: HttpRequest, reason: str = "") -> JsonResponse:
    """CSRF_FAILURE_VIEW: a JSON 403 for the React client. Django's reason text is not echoed back."""
    return json_error_response(
        403,
        "csrf_failed",
        "The request was refused because its CSRF token was missing or invalid. Reload the page and try again.",
        request=request,
    )

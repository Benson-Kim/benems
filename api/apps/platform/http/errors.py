"""JSON error responses shared by the middleware, the CSRF failure view and API views."""

from __future__ import annotations

import logging
import sys
from collections.abc import Iterable, Mapping
from typing import Any

from django.core.exceptions import PermissionDenied, SuspiciousOperation
from django.db import InterfaceError, OperationalError
from django.http import Http404, HttpRequest, JsonResponse

from apps.platform.domain.errors import DomainError, RateLimitError

logger = logging.getLogger(__name__)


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


def exception_response(request: HttpRequest, exception: BaseException | None) -> JsonResponse:
    """The JSON answer to any exception, with no detail of an unexpected one."""
    if isinstance(exception, DomainError):
        response = json_error_response(
            exception.status_code, exception.code, exception.message, request=request, details=exception.details
        )
        if isinstance(exception, RateLimitError) and "retry_after" in exception.details:
            response["Retry-After"] = str(exception.details["retry_after"])
        return response
    if isinstance(exception, PermissionDenied):
        return json_error_response(403, "permission_denied", "You do not have permission to do this.", request=request)
    if isinstance(exception, Http404):
        return json_error_response(404, "not_found", "The requested item was not found.", request=request)
    if isinstance(exception, SuspiciousOperation):
        logger.warning("Suspicious request refused: %s", type(exception).__name__)
        return json_error_response(400, "bad_request", "The request could not be processed.", request=request)
    if isinstance(exception, OperationalError | InterfaceError):
        logger.error("Database unavailable", exc_info=exception)
        return unavailable_response(request)
    logger.error("Unhandled error", exc_info=exception)
    return json_error_response(500, "server_error", "Something went wrong on our side.", request=request)


def refused(request: HttpRequest, exception: Exception | None = None) -> JsonResponse:
    """Error handler for a 400, 403 or 404 raised by middleware, outside any view."""
    return exception_response(request, exception)


def failed(request: HttpRequest) -> JsonResponse:
    """Error handler for any other exception raised by middleware, such as a lost database connection
    while the session is loaded or saved. It is called while that exception is being handled."""
    return exception_response(request, sys.exc_info()[1])


def method_not_allowed(request: HttpRequest, allowed: Iterable[str]) -> JsonResponse:
    response = json_error_response(405, "method_not_allowed", "This method is not allowed here.", request=request)
    response["Allow"] = ", ".join(sorted(allowed))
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

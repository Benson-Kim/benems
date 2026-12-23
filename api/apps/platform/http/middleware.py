"""Platform middleware. See MIDDLEWARE in config/settings/base.py for the order these run in."""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable

from django.contrib.auth import logout
from django.core.exceptions import PermissionDenied, SuspiciousOperation
from django.db import DatabaseError, InterfaceError, OperationalError
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBase
from django.utils import timezone

from apps.identity.models import AppUser
from apps.identity.services.sessions import SESSION_RECORD_KEY, resolve_session
from apps.platform.domain.errors import DomainError
from apps.platform.http.errors import json_error_response, unavailable_response
from apps.platform.http.request_id import current_request_id
from apps.platform.services.rls import ActorContext, actor_context_for_user, rls_transaction

logger = logging.getLogger(__name__)

GetResponse = Callable[[HttpRequest], HttpResponseBase]

REQUEST_ID_HEADER = "X-Request-Id"
REQUEST_ID_ATTR = "request_id"
ACTOR_CONTEXT_ATTR = "actor_context"
_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

NO_STORE_PREFIXES = ("/api/", "/health/")
PERMISSIONS_POLICY = ", ".join(
    [
        "accelerometer=()",
        "autoplay=()",
        "camera=()",
        "display-capture=()",
        "geolocation=()",
        "gyroscope=()",
        "magnetometer=()",
        "microphone=()",
        "payment=()",
        "usb=()",
        # Passkeys (WebAuthn) are used on this origin only.
        "publickey-credentials-create=(self)",
        "publickey-credentials-get=(self)",
    ]
)


def _is_api_path(path: str) -> bool:
    return path.startswith("/api/")


def get_request_id(request: HttpRequest) -> str:
    value = getattr(request, REQUEST_ID_ATTR, "")
    return value if isinstance(value, str) else ""


def get_actor_context(request: HttpRequest) -> ActorContext | None:
    value = getattr(request, ACTOR_CONTEXT_ATTR, None)
    return value if isinstance(value, ActorContext) else None


class RequestIdMiddleware:
    """Accept a well-formed inbound X-Request-Id or generate one, and echo it on the response."""

    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        inbound = request.headers.get(REQUEST_ID_HEADER, "")
        request_id = inbound if _REQUEST_ID_PATTERN.fullmatch(inbound) else uuid.uuid4().hex
        setattr(request, REQUEST_ID_ATTR, request_id)
        token = current_request_id.set(request_id)
        try:
            response = self.get_response(request)
        finally:
            current_request_id.reset(token)
        response[REQUEST_ID_HEADER] = request_id
        return response


# Reachable while an account still has to enrol MFA: sign-in, MFA enrolment, client config and /me.
_ENROLMENT_PREFIXES = ("/api/v1/auth/", "/api/v1/account/authenticators/")
_ENROLMENT_PATHS = frozenset({"/api/v1/config", "/api/v1/me"})
_ENROLMENT_BLOCKED = frozenset({"/api/v1/auth/step-up"})


def _allowed_before_enrolment(path: str) -> bool:
    if not _is_api_path(path) or path in _ENROLMENT_PATHS:
        return True
    return path.startswith(_ENROLMENT_PREFIXES) and path not in _ENROLMENT_BLOCKED


class SessionSecurityMiddleware:
    """Fail closed on every authenticated request.

    The account must be allowed in (AppUser.access_refusal) and the session must have been registered
    at sign-in and pass UserSession.enforce: unrevoked, on the current authorization revision, inside
    its tier's idle and absolute limits. Any failure flushes the session and returns 401. An account
    that has not enrolled MFA may only reach sign-in and enrolment routes until it does.
    """

    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            try:
                failure = self._failure(request, user)
            except DatabaseError:
                logger.exception("Session check could not reach the database")
                return unavailable_response(request)
            if failure is not None:
                logger.info("Session refused: %s", failure, extra={"user_id": str(user.pk), "reason": failure})
                logout(request)
                return json_error_response(401, failure, "Your session has ended. Sign in again.", request=request)
            if user.must_enroll_mfa and not _allowed_before_enrolment(request.path):
                return json_error_response(
                    403,
                    "mfa_enrollment_required",
                    "Set up multi-factor authentication before continuing.",
                    request=request,
                )
        return self.get_response(request)

    def _failure(self, request: HttpRequest, user: object) -> str | None:
        if not isinstance(user, AppUser):
            return "session_invalid"
        refusal = user.access_refusal()
        if refusal is not None:
            return refusal
        session_key = request.session.session_key
        ctx = actor_context_for_user(user)
        if not session_key or ctx is None:
            return "session_invalid"
        with rls_transaction(ctx):
            record = resolve_session(user, session_key, request.session.get(SESSION_RECORD_KEY))
            if record is None:
                return "session_invalid"
            return record.enforce(user, timezone.now())


class ApiExceptionMiddleware:
    """Turn typed domain errors, and any unhandled error under /api/, into JSON without a traceback."""

    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        return self.get_response(request)

    def process_exception(self, request: HttpRequest, exception: Exception) -> HttpResponse | None:
        if isinstance(exception, DomainError):
            return json_error_response(
                exception.status_code, exception.code, exception.message, request=request, details=exception.details
            )
        if not _is_api_path(request.path):
            return None
        if isinstance(exception, PermissionDenied):
            return json_error_response(
                403, "permission_denied", "You do not have permission to do this.", request=request
            )
        if isinstance(exception, Http404):
            return json_error_response(404, "not_found", "The requested item was not found.", request=request)
        if isinstance(exception, SuspiciousOperation):
            logger.warning("Suspicious API request refused: %s", type(exception).__name__)
            return json_error_response(400, "bad_request", "The request could not be processed.", request=request)
        if isinstance(exception, OperationalError | InterfaceError):
            logger.exception("Database unavailable")
            return unavailable_response(request)
        logger.exception("Unhandled API error")
        return json_error_response(500, "server_error", "Something went wrong on our side.", request=request)


class SecurityHeadersMiddleware:
    """Permissions-Policy everywhere; API and health responses are never stored by any cache."""

    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        response = self.get_response(request)
        if "Permissions-Policy" not in response:
            response["Permissions-Policy"] = PERMISSIONS_POLICY
        if "Cross-Origin-Resource-Policy" not in response:
            response["Cross-Origin-Resource-Policy"] = "same-origin"
        if request.path.startswith(NO_STORE_PREFIXES):
            response["Cache-Control"] = "no-store, private"
            response["Pragma"] = "no-cache"
        return response


class RlsRequestScopeMiddleware:
    """Attach the request's ActorContext, derived only from the authenticated request.user.

    No client-supplied header can name or change the actor. Services pass this context to
    rls_transaction(); anonymous requests get None.
    """

    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        setattr(request, ACTOR_CONTEXT_ATTR, actor_context_for_user(getattr(request, "user", None)))
        return self.get_response(request)

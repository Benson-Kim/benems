"""Platform middleware. See MIDDLEWARE in config/settings/base.py for the order these run in."""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable
from typing import Any

from allauth.account.internal.flows.login import clear_authentication_records
from allauth.core.exceptions import ImmediateHttpResponse, ReauthenticationRequired
from django.conf import settings
from django.contrib.auth import logout
from django.db import DatabaseError
from django.http import HttpRequest, HttpResponse, HttpResponseBase
from django.utils import timezone

from apps.identity.models import AppUser
from apps.identity.services.sessions import SESSION_RECORD_KEY, SESSION_REFUSAL_ATTR, resolve_session
from apps.platform.domain.errors import DomainError, ValidationError
from apps.platform.http.body import MAX_BODY_BYTES, allow_body, read_json_body
from apps.platform.http.errors import exception_response, json_error_response, unavailable_response
from apps.platform.http.request_id import current_request_id
from apps.platform.services.rls import ActorContext, actor_context_for_user, rls_transaction

logger = logging.getLogger(__name__)

GetResponse = Callable[[HttpRequest], HttpResponseBase]

REQUEST_ID_HEADER = "X-Request-Id"
REQUEST_ID_ATTR = "request_id"
ACTOR_CONTEXT_ATTR = "actor_context"
_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

CALLS_PREFIX = "/calls/"
_CALL_DEVICES = ("camera", "microphone", "display-capture", "autoplay")
_UNUSED_FEATURES = ("accelerometer", "geolocation", "gyroscope", "magnetometer", "payment", "usb")
# Passkeys are used on this origin only.
_PASSKEYS = ("publickey-credentials-create", "publickey-credentials-get")


def _permissions_policy(*, calls: bool) -> str:
    allowed = (*_CALL_DEVICES, *_PASSKEYS) if calls else _PASSKEYS
    features = (*_CALL_DEVICES, *_PASSKEYS, *_UNUSED_FEATURES)
    return ", ".join(f"{name}=({'self' if name in allowed else ''})" for name in features)


PERMISSIONS_POLICY = _permissions_policy(calls=False)
CALLS_PERMISSIONS_POLICY = _permissions_policy(calls=True)


def _opens_a_call(request: HttpRequest) -> bool:
    """A page the browser itself navigates to. One loaded inside another page, or by a browser that does not say
    which it is, gets no camera or microphone."""
    return request.path.startswith(CALLS_PREFIX) and request.headers.get("Sec-Fetch-Dest") == "document"


def _is_api_path(path: str) -> bool:
    return path == "/api" or path.startswith("/api/")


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
_ENROLMENT_PATHS = frozenset(
    {
        "/api/v1/config",
        "/api/v1/me",
        "/api/v1/account/authenticators",
        "/health/",
        "/health/live",
        "/health/ready",
    }
)
_ENROLMENT_BLOCKED = frozenset({"/api/v1/auth/step-up"})


def allowed_before_enrolment(path: str) -> bool:
    if path in _ENROLMENT_PATHS:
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
        try:
            refusal = self._refusal(request)
        except DatabaseError:
            logger.exception("Session check could not reach the database")
            return unavailable_response(request)
        return refusal if refusal is not None else self.get_response(request)

    def _refusal(self, request: HttpRequest) -> HttpResponse | None:
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            return None
        failure = self._failure(request, user)
        if failure is not None:
            logger.info("Session refused: %s", failure, extra={"user_id": str(user.pk), "reason": failure})
            setattr(request, SESSION_REFUSAL_ATTR, failure)
            logout(request)
            return json_error_response(401, failure, "Your session has ended. Sign in again.", request=request)
        if user.must_enroll_mfa and not allowed_before_enrolment(request.path):
            return json_error_response(
                403,
                "mfa_enrollment_required",
                "Set up multi-factor authentication before continuing.",
                request=request,
            )
        return None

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
            record = resolve_session(
                user,
                session_key,
                request.session.get(SESSION_RECORD_KEY),
                on_rebind=lambda: clear_authentication_records(request),
            )
            if record is None:
                return "session_invalid"
            return record.enforce(user, timezone.now())


class ApiExceptionMiddleware:
    """Turn typed domain errors, and any unhandled error under /api/, into JSON without a traceback.
    Errors raised by other middleware never reach this hook; the error handlers in config.urls answer them."""

    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        return self.get_response(request)

    def process_exception(self, request: HttpRequest, exception: Exception) -> HttpResponse | None:
        if isinstance(exception, ImmediateHttpResponse | ReauthenticationRequired):
            # The account middleware outside this one turns these into the response they carry.
            return None
        if isinstance(exception, DomainError) or _is_api_path(request.path):
            return exception_response(request, exception)
        return None


RAW_BODY_METHODS = "raw_body_methods"
BODY_LIMITS = "body_limits"
_BODILESS_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})


class ApiBodyMiddleware:
    """Hold every API request to one body limit and to JSON, the library sign-in routes included.

    A view that takes an upload names the methods in RAW_BODY_METHODS and applies its own limit; one whose JSON may be
    larger gives the size for each method in BODY_LIMITS. Runs before the CSRF check, which would otherwise read a form
    body of any size.
    """

    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        return self.get_response(request)

    def process_view(
        self, request: HttpRequest, view: Callable[..., HttpResponseBase], args: Any, kwargs: Any
    ) -> HttpResponse | None:
        method = request.method or "GET"
        if not _is_api_path(request.path) or method in _BODILESS_METHODS:
            return None
        if method in getattr(view, RAW_BODY_METHODS, frozenset()):
            return None
        allow_body(request, getattr(view, BODY_LIMITS, {}).get(method, MAX_BODY_BYTES))
        try:
            read_json_body(request)
        except ValidationError as refusal:
            return exception_response(request, refusal)
        return None


class SecurityHeadersMiddleware:
    """Device and isolation rules on every response, and no cache keeps any but the static files, which hold no
    record and carry a rule of their own."""

    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        response = self.get_response(request)
        if "Permissions-Policy" not in response:
            response["Permissions-Policy"] = CALLS_PERMISSIONS_POLICY if _opens_a_call(request) else PERMISSIONS_POLICY
        if "Cross-Origin-Resource-Policy" not in response:
            response["Cross-Origin-Resource-Policy"] = "same-origin"
        response["Cross-Origin-Embedder-Policy"] = "credentialless"
        if not request.path.startswith(settings.STATIC_URL):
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

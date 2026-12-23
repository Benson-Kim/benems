"""View decorators for the identity API. Each one also records what it enforces on the view, so the
OpenAPI document describes exactly the checks that run.

Apply in this order (outermost first): require_authenticated, require_policy, require_step_up_mfa,
require_if_match (from apps.platform.http.etag), idempotent_endpoint. CSRF protection covers every unsafe
method and is never switched off.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from typing import Any, TypeVar, cast

from django.db import connection
from django.http import HttpRequest, HttpResponseBase, JsonResponse
from django.utils import timezone

from apps.identity.api.routing import read_body
from apps.identity.domain.policy import RULES, Action, has_role_for
from apps.identity.models import AppUser
from apps.identity.services.authorization import load_actor
from apps.identity.services.sessions import STEP_UP_MAX_AGE_SECONDS, find_session, step_up_is_fresh
from apps.platform.domain.errors import (
    AuthRequiredError,
    PermissionDeniedError,
    StepUpRequiredError,
    ValidationError,
)
from apps.platform.http.middleware import get_actor_context
from apps.platform.services.idempotency import compute_request_hash, lookup_idempotency, store_idempotency
from apps.platform.services.rls import ActorContext, rls_transaction

View = Callable[..., HttpResponseBase]
_V = TypeVar("_V", bound=View)

IDEMPOTENCY_HEADER = "Idempotency-Key"

# Attribute names the OpenAPI builder reads.
REQUIRES_AUTH = "requires_auth"
POLICY_ACTION = "policy_action"
STEP_UP_MAX_AGE = "step_up_max_age"
IDEMPOTENT = "idempotent"


def _mark(view: View, name: str, value: object) -> None:
    setattr(view, name, value)


def current_user(request: HttpRequest) -> AppUser:
    user = getattr(request, "user", None)
    if not isinstance(user, AppUser) or not user.is_authenticated:
        raise AuthRequiredError()
    return user


def actor_context(request: HttpRequest) -> ActorContext:
    ctx = get_actor_context(request)
    if ctx is None:
        raise AuthRequiredError()
    return ctx


def require_authenticated[V: View](view: V) -> V:
    @wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        current_user(request)
        actor_context(request)
        return view(request, *args, **kwargs)

    _mark(wrapper, REQUIRES_AUTH, True)
    return cast(V, wrapper)


def require_policy(action: Action) -> Callable[[_V], _V]:
    """Coarse gate: the actor must hold a live role that may perform ``action`` somewhere.

    The service then evaluates the full policy (scope, tier, separation of duties) for the target.
    """

    def decorate(view: _V) -> _V:
        @wraps(view)
        def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
            user = current_user(request)
            if not has_role_for(load_actor(user), action, timezone.now()):
                raise PermissionDeniedError(
                    RULES[action].refusal, details={"policy_id": f"{RULES[action].policy_id}:role-denied"}
                )
            return view(request, *args, **kwargs)

        _mark(wrapper, POLICY_ACTION, action)
        return cast(_V, wrapper)

    return decorate


def require_step_up_mfa(max_age_seconds: int = STEP_UP_MAX_AGE_SECONDS) -> Callable[[_V], _V]:
    """The current session must have passed an MFA check (POST /api/v1/auth/step-up) recently."""

    def decorate(view: _V) -> _V:
        @wraps(view)
        def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
            ctx = actor_context(request)
            session_key = request.session.session_key or ""
            with rls_transaction(ctx):
                session = find_session(session_key) if session_key else None
            if not step_up_is_fresh(session, now=timezone.now(), max_age_seconds=max_age_seconds):
                raise StepUpRequiredError(details={"max_age_seconds": max_age_seconds})
            return view(request, *args, **kwargs)

        _mark(wrapper, STEP_UP_MAX_AGE, max_age_seconds)
        return cast(_V, wrapper)

    return decorate


@dataclass(slots=True)
class _Replay(Exception):
    status_code: int
    body: Any


def _replay(status_code: int, body: Any) -> JsonResponse:
    response = JsonResponse(body, status=status_code, safe=False)
    response["Idempotent-Replayed"] = "true"
    return response


def _hold_key_and_actor(user: AppUser, key: str, method: str, path: str) -> None:
    """Serialize the request with its own retries and with changes to the actor's authority.

    A retry of the same key waits for the first attempt and then replays it. The actor's row is held
    for share, so revoking the actor's access (which bumps that row) waits for this request to finish,
    and a request that starts after the revocation sees it: no write runs on authority already gone.
    """
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [f"idempotency:{user.pk}:{method}:{path}:{key}"]
        )
        cursor.execute("SELECT 1 FROM identity_appuser WHERE id = %s FOR SHARE", [user.pk])


def idempotent_endpoint[V: View](view: V) -> V:
    """Require an Idempotency-Key and run the view at most once per (actor, key, method, path).

    A repeat with the same body replays the stored response; the same key with a different body is a
    409. The view's writes and the stored response commit together, so a crash cannot leave one
    without the other. Only successful JSON responses are stored; a failure can be retried.
    """

    @wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        user = current_user(request)
        ctx = actor_context(request)
        key = request.headers.get(IDEMPOTENCY_HEADER, "")
        if not key:
            raise ValidationError(
                f"The {IDEMPOTENCY_HEADER} header is required.", details={"header": IDEMPOTENCY_HEADER}
            )
        method = request.method or "POST"
        request_hash = compute_request_hash(method, request.path, read_body(request))
        try:
            with rls_transaction(ctx):
                _hold_key_and_actor(user, key, method, request.path)
                stored = lookup_idempotency(
                    actor_id=user.pk, key=key, method=method, path=request.path, request_hash=request_hash
                )
                if stored is not None:
                    raise _Replay(stored.status_code, stored.response_body)
                response = view(request, *args, **kwargs)
                if isinstance(response, JsonResponse) and 200 <= response.status_code < 300:
                    body = json.loads(response.content)
                    record, created = store_idempotency(
                        actor_id=user.pk,
                        key=key,
                        method=method,
                        path=request.path,
                        request_hash=request_hash,
                        status_code=response.status_code,
                        response_body=body,
                    )
                    if not created:
                        # A concurrent duplicate committed first: undo this run and replay that one.
                        raise _Replay(record.status_code, record.response_body)
        except _Replay as replay:
            return _replay(replay.status_code, replay.body)
        return response

    _mark(wrapper, IDEMPOTENT, True)
    return cast(V, wrapper)

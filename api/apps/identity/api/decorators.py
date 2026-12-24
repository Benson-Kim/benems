"""View decorators for the identity API. Each one also records what it enforces on the view, so the
OpenAPI document describes exactly the checks that run.

Apply in this order (outermost first): require_authenticated, require_policy, require_step_up_mfa,
require_if_match (from apps.platform.http.etag), rate_limited, idempotent_endpoint. CSRF protection covers every unsafe
method and is never switched off.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from typing import Any, TypeVar, cast, overload

from django.db import connection, transaction
from django.db.models import Q
from django.http import HttpRequest, HttpResponse, HttpResponseBase, JsonResponse
from django.utils import timezone

from apps.identity.domain.policy import RULES, Action, has_role_for
from apps.identity.models import AppUser, RoleGrant
from apps.identity.services.authorization import load_actor, require_current
from apps.identity.services.sessions import STEP_UP_MAX_AGE_SECONDS, find_session, step_up_is_fresh
from apps.platform.domain.errors import (
    AuthRequiredError,
    PermissionDeniedError,
    RateLimitError,
    StepUpRequiredError,
)
from apps.platform.http.body import read_body
from apps.platform.http.etag import ETAG
from apps.platform.http.middleware import get_actor_context
from apps.platform.models import IdempotencyRecord
from apps.platform.services.idempotency import (
    assert_answer_kept,
    clean_idempotency_key,
    compute_request_hash,
    lookup_idempotency,
    store_idempotency,
)
from apps.platform.services.ratelimit import check_rate_limit
from apps.platform.services.rls import ActorContext, rls_transaction

View = Callable[..., HttpResponseBase]
_V = TypeVar("_V", bound=View)
# Answers a retry: called with the request, the id in the first answer (None when it had none) and the URL's
# arguments, it reads the record again as the person and raises when they may no longer see it.
Recall = Callable[..., JsonResponse]

IDEMPOTENCY_HEADER = "Idempotency-Key"
NO_CONTENT = 204

# Called with the request, the stored response body and the view's URL arguments before a replay is sent.
ReplayGuard = Callable[..., object]

# Attribute names the OpenAPI builder reads.
REQUIRES_AUTH = "requires_auth"
POLICY_ACTION = "policy_action"
STEP_UP_MAX_AGE = "step_up_max_age"
IDEMPOTENT = "idempotent"
RATE_LIMITED = "rate_limited"
RECALLS = "recalls"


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
    record: IdempotencyRecord


def _receipt(body: Any) -> dict[str, str]:
    """What is kept of an answer that is read again for a retry: the record's id, and nothing about a person."""
    return {"id": str(body["id"])} if isinstance(body, dict) and "id" in body else {}


def _replay(request: HttpRequest, record: IdempotencyRecord, recall: Recall | None, **kwargs: Any) -> HttpResponse:
    response: HttpResponse
    if recall is not None and record.status_code != NO_CONTENT:
        kept = record.response_body.get("id")
        response = recall(request, uuid.UUID(kept) if kept else None, **kwargs)
        response.status_code = record.status_code
    else:
        response = (
            HttpResponse(status=NO_CONTENT)
            if record.status_code == NO_CONTENT
            else JsonResponse(record.response_body, status=record.status_code, safe=False)
        )
        if record.etag:
            response[ETAG] = record.etag
    response["Idempotent-Replayed"] = "true"
    return response


def _is_storable(response: HttpResponseBase) -> bool:
    if response.status_code == NO_CONTENT:
        return True
    return isinstance(response, JsonResponse) and 200 <= response.status_code < 300


def _hold_key(user: AppUser, key: str, method: str, path: str) -> None:
    """A retry of the same key waits for the first attempt and then replays it."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                [f"idempotency:{user.pk}:{method}:{path}:{key}"],
            )


def confirm_actor(user: AppUser) -> None:
    """Refuse an account disabled or changed since the request began. This waits for a change in flight,
    then gives the row back: the service that writes locks every account it needs in one order."""
    if connection.vendor != "postgresql":
        require_current(user, AppUser.objects.filter(pk=user.pk).first())
        return
    savepoint = transaction.savepoint()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM identity_appuser WHERE id = %s FOR SHARE", [user.pk])
        require_current(user, AppUser.objects.filter(pk=user.pk).first())
    finally:
        transaction.savepoint_rollback(savepoint)


def rate_limited(scope: str, limit: int, window_seconds: int, key: Callable[[HttpRequest], str]) -> Callable[[_V], _V]:
    """Count every attempt, committed on its own, so a refused or failed request still uses up the limit.
    Apply outside idempotent_endpoint, whose transaction would undo the count."""

    def decorate(view: _V) -> _V:
        @wraps(view)
        def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
            if not check_rate_limit(f"{scope}:{key(request)}", limit, window_seconds):
                raise RateLimitError("Too many attempts. Try again later.", details={"retry_after": window_seconds})
            return view(request, *args, **kwargs)

        _mark(wrapper, RATE_LIMITED, True)
        return cast(_V, wrapper)

    return decorate


def _assert_access_kept(user: AppUser, record: IdempotencyRecord) -> None:
    """Refuse a replay once any access the person held when the answer was stored has ended."""
    now = timezone.now()
    ended = RoleGrant.objects.filter(
        Q(revoked_at__gte=record.created_at) | Q(valid_until__gte=record.created_at, valid_until__lte=now), user=user
    )
    if ended.exists():
        raise PermissionDeniedError("Your access changed since you sent this request. Load the record again.")


@overload
def idempotent_endpoint[V: View](view: V) -> V: ...
@overload
def idempotent_endpoint[V: View](*, recall: Recall) -> Callable[[V], V]: ...
@overload
def idempotent_endpoint[V: View](*, replay_guard: ReplayGuard) -> Callable[[V], V]: ...
def idempotent_endpoint(
    view: View | None = None, *, recall: Recall | None = None, replay_guard: ReplayGuard | None = None
) -> Any:
    """Require an Idempotency-Key and run the view at most once per (actor, key, method, path).

    A repeat with the same body replays the stored response; the same key with a different body is a
    409. The view's writes and the stored response commit together, so a crash cannot leave one
    without the other. Successful JSON and empty (204) responses are stored; a failure can be retried.

    An endpoint that answers with personal data passes ``recall``. Then only the record's id is stored, and a
    retry gets the record as it is by then, after the same checks as any other read of it.

    A stored response is authorized again before it is repeated. ``replay_guard`` raises to refuse, and what it
    writes, such as an audit event, is kept. Without one, the person must still hold all the access they had when
    the answer was stored.
    """
    if view is None:
        return lambda decorated: _idempotent(decorated, recall, replay_guard)
    return _idempotent(view, recall, replay_guard)


def _idempotent[V: View](view: V, recall: Recall | None, replay_guard: ReplayGuard | None) -> V:
    @wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        user = current_user(request)
        ctx = actor_context(request)
        key = clean_idempotency_key(request.headers.get(IDEMPOTENCY_HEADER, ""))
        method = request.method or "POST"
        request_hash = compute_request_hash(method, request.get_full_path(), read_body(request) or b"{}")

        try:
            with rls_transaction(ctx):
                _hold_key(user, key, method, request.path)
                confirm_actor(user)
                stored = lookup_idempotency(
                    actor_id=user.pk, key=key, method=method, path=request.path, request_hash=request_hash
                )
                if stored is not None:
                    raise _Replay(stored)
                response = view(request, *args, **kwargs)
                if _is_storable(response):
                    body = json.loads(response.content) if isinstance(response, JsonResponse) else {}
                    record, created = store_idempotency(
                        actor_id=user.pk,
                        key=key,
                        method=method,
                        path=request.path,
                        request_hash=request_hash,
                        status_code=response.status_code,
                        response_body=body if recall is None else _receipt(body),
                        etag=response.headers.get(ETAG, ""),
                    )
                    if not created:
                        # A concurrent duplicate committed first: undo this run and replay that one.
                        raise _Replay(record)
        except _Replay as replay:
            if replay.record.status_code != NO_CONTENT:
                assert_answer_kept(replay.record)
            if recall is None:
                with rls_transaction(ctx):
                    confirm_actor(user)
                    if replay_guard is None:
                        _assert_access_kept(user, replay.record)
                    else:
                        replay_guard(request, replay.record.response_body, **kwargs)
            return _replay(request, replay.record, recall, **kwargs)
        return response

    _mark(wrapper, IDEMPOTENT, True)
    _mark(wrapper, RECALLS, recall is not None)
    return cast(V, wrapper)

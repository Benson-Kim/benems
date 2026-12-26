"""The signed-in account's own sessions."""

from __future__ import annotations

import uuid

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.utils import timezone

from apps.identity.api import schemas as s
from apps.identity.api.decorators import actor_context, current_user, idempotent_endpoint, require_authenticated
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, respond
from apps.identity.http.compartment import own_account_only
from apps.identity.models import UserSession
from apps.identity.services import sessions
from apps.platform.services.rls import rls_transaction


def session_response(session: UserSession, current_key: str) -> s.SessionResponse:
    return s.SessionResponse(
        id=session.id,
        created_at=session.created_at,
        last_seen_at=session.last_seen_at,
        absolute_expires_at=session.absolute_expires_at,
        is_privileged=session.is_privileged,
        is_current=bool(current_key) and session.session_key_hash == sessions.session_key_hash(current_key),
        user_agent=session.user_agent,
        step_up_verified_at=session.mfa_verified_at,
    )


@own_account_only
@endpoint(EndpointSpec("listSessions", "Active sessions of the signed-in account.", "sessions", s.SessionListResponse))
@require_authenticated
def list_sessions(request: HttpRequest) -> JsonResponse:
    user = current_user(request)
    session_key = request.session.session_key or ""
    with rls_transaction(actor_context(request)):
        items = sessions.list_active_sessions(user, now=timezone.now())
    return respond(s.SessionListResponse(items=[session_response(item, session_key) for item in items]))


@own_account_only
@endpoint(EndpointSpec("revokeSession", "Sign out one of your sessions.", "sessions", None, status=204, errors=(404,)))
@require_authenticated
def revoke_session(request: HttpRequest, session_id: uuid.UUID) -> HttpResponse:
    with rls_transaction(actor_context(request)):
        sessions.revoke_session(current_user(request), session_id, now=timezone.now())
    return HttpResponse(status=204)


@own_account_only
@endpoint(
    EndpointSpec(
        "revokeOtherSessions",
        "Sign out every session except this one.",
        "sessions",
        s.RevokedCountResponse,
        request=s.EmptyRequest,
    )
)
@require_authenticated
@idempotent_endpoint
def revoke_other_sessions(request: HttpRequest) -> JsonResponse:
    parse_body(request, s.EmptyRequest)
    count = sessions.revoke_other_sessions(current_user(request), request.session.session_key or "", now=timezone.now())
    return respond(s.RevokedCountResponse(revoked=count))

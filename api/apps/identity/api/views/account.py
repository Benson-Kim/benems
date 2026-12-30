"""The signed-in account and its step-up verification."""

from __future__ import annotations

from datetime import datetime

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api import schemas as s
from apps.identity.api.decorators import actor_context, current_user, require_authenticated
from apps.identity.api.mfa_proof import STEP_UP_WINDOW, latest_mfa_proof
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, respond
from apps.identity.api.views.grants import grant_responses
from apps.identity.api.views.sessions import session_response
from apps.identity.http.compartment import bootstrap_self_only, own_account_only
from apps.identity.models import RoleGrant
from apps.identity.services import sessions
from apps.identity.services.authorization import grant_facts
from apps.platform.domain.errors import StepUpRequiredError
from apps.platform.services.rls import rls_transaction


def primary_grant(own: list[RoleGrant], now: datetime) -> RoleGrant | None:
    live = [g for g in own if grant_facts(g).is_live(now)]
    return min(live, key=lambda g: (g.valid_from, g.created_at, g.id), default=None)


@bootstrap_self_only
@endpoint(EndpointSpec("getMe", "The signed-in account, its grants and the current session.", "account", s.MeResponse))
@require_authenticated
def me(request: HttpRequest) -> JsonResponse:
    user = current_user(request)
    session_key = request.session.session_key or ""
    now = timezone.now()
    with rls_transaction(actor_context(request)):
        own = list(user.role_grants.filter(revoked_at__isnull=True).order_by("created_at", "id"))
        current = sessions.find_session(session_key) if session_key else None
    primary = primary_grant(own, now)
    return respond(
        s.MeResponse(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            member_id=user.member_id,
            must_enroll_mfa=user.must_enroll_mfa,
            requires_passkey=user.requires_passkey,
            mfa_enrolled_at=user.mfa_enrolled_at,
            grants=grant_responses(own, with_email=True),
            primary_grant_id=primary.id if primary else None,
            session=session_response(current, session_key) if current else None,
        )
    )


@own_account_only
@endpoint(
    EndpointSpec(
        "stepUp",
        "Mark this session as MFA-verified after a fresh MFA reauthentication.",
        "account",
        s.StepUpResponse,
        request=s.EmptyRequest,
    )
)
@require_authenticated
def step_up(request: HttpRequest) -> JsonResponse:
    parse_body(request, s.EmptyRequest)
    now = timezone.now()
    user = current_user(request)
    verified_at = latest_mfa_proof(request, user, user.mfa_authenticator_types(), now)
    if verified_at is None:
        raise StepUpRequiredError("Confirm with your authenticator first, then try again.")
    session_key = request.session.session_key or ""
    with rls_transaction(actor_context(request)):
        session = sessions.find_session(session_key) if session_key else None
        if session is None:
            raise StepUpRequiredError("This session is not recognised. Sign in again.")
        sessions.mark_step_up_verified(session, verified_at)
    return respond(s.StepUpResponse(verified_at=verified_at, expires_at=verified_at + STEP_UP_WINDOW))

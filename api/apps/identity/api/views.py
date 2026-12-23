"""Thin controllers: parse a strict DTO, call one service inside the actor's RLS transaction, and
serialize the result. No view writes to a model directly."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import cast

from allauth.account.authentication import get_authentication_records
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.utils import timezone

from apps.identity.api import schemas as s
from apps.identity.api.decorators import (
    actor_context,
    current_user,
    idempotent_endpoint,
    require_authenticated,
    require_policy,
    require_step_up_mfa,
)
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.domain.policy import Action
from apps.identity.domain.roles import Role, ScopeType, SensitivityTier
from apps.identity.models import AccessRequest, Invitation, MfaRecoveryRequest, RoleGrant, ScopeNode, UserSession
from apps.identity.services import access_requests, grants, invitations, recovery, scopes, sessions
from apps.identity.services.authorization import grant_facts
from apps.platform.domain.errors import RateLimitError, StepUpRequiredError
from apps.platform.services.paging import Page
from apps.platform.services.ratelimit import check_rate_limit, extract_client_ip, hash_ip
from apps.platform.services.rls import rls_transaction

STEP_UP_WINDOW = timedelta(seconds=sessions.STEP_UP_MAX_AGE_SECONDS)
ACCEPT_LIMIT_PER_HOUR = 10


def _grant(grant: RoleGrant, parents: dict[uuid.UUID, scopes.ParentEvent]) -> s.GrantResponse:
    parent = parents.get(grant.scope_id) if grant.scope_id else None
    return s.GrantResponse(
        id=grant.id,
        user_id=grant.user_id,
        role=Role(grant.role),
        scope_type=ScopeType(grant.scope_type),
        scope_id=grant.scope_id,
        scope_ref=grant.scope_ref,
        include_descendants=grant.include_descendants,
        parent_event_id=parent.event_id if parent else None,
        parent_event_ref=parent.name if parent else "",
        sensitivity_tier=SensitivityTier(grant.sensitivity_tier),
        has_safeguarding_grant=grant.has_safeguarding_grant,
        valid_from=grant.valid_from,
        valid_until=grant.valid_until,
        approved_by_id=grant.approved_by_id,
        revoked_at=grant.revoked_at,
        created_at=grant.created_at,
    )


def _session(session: UserSession, current_key: str) -> s.SessionResponse:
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


def _grants(items: list[RoleGrant]) -> list[s.GrantResponse]:
    parents = scopes.parent_events(item.scope_id for item in items)
    return [_grant(item, parents) for item in items]


def _invitations(items: list[Invitation]) -> list[s.InvitationResponse]:
    parents = scopes.parent_events(item.scope_id for item in items)
    return [_invitation(item, parents) for item in items]


def _scope(node: ScopeNode) -> s.ScopeResponse:
    return s.ScopeResponse(
        id=node.id,
        kind=ScopeType(node.kind),
        name=node.name,
        parent_id=node.parent_id,
        parent_name=node.parent.name if node.parent else "",
        created_at=node.created_at,
    )


def _invitation(invitation: Invitation, parents: dict[uuid.UUID, scopes.ParentEvent]) -> s.InvitationResponse:
    parent = parents.get(invitation.scope_id) if invitation.scope_id else None
    return s.InvitationResponse(
        id=invitation.id,
        email=invitation.email,
        intended_role=Role(invitation.intended_role),
        scope_type=ScopeType(invitation.scope_type),
        scope_id=invitation.scope_id,
        scope_ref=invitation.scope_ref,
        include_descendants=invitation.include_descendants,
        parent_event_id=parent.event_id if parent else None,
        parent_event_ref=parent.name if parent else "",
        sensitivity_tier=SensitivityTier(invitation.sensitivity_tier),
        invited_by_id=invitation.invited_by_id,
        created_at=invitation.created_at,
        expires_at=invitation.expires_at,
        consumed_at=invitation.consumed_at,
        revoked_at=invitation.revoked_at,
    )


def _recovery(item: MfaRecoveryRequest) -> s.RecoveryResponse:
    return s.RecoveryResponse(
        id=item.id,
        user_id=item.user_id,
        requested_by_id=item.requested_by_id,
        approved_by_id=item.approved_by_id,
        status=item.status_at(timezone.now()),
        reason=item.reason,
        created_at=item.created_at,
        expires_at=item.expires_at,
        decided_at=item.decided_at,
        completed_at=item.completed_at,
    )


def _access_request(item: AccessRequest) -> s.AccessRequestResponse:
    return s.AccessRequestResponse(
        id=item.id,
        requester_id=item.requester_id,
        kind=cast(s.AccessRequestKind, item.kind),
        reason=item.reason,
        path=item.path,
        refusal=item.refusal,
        status=cast(s.AccessRequestStatus, item.status),
        decided_by_id=item.decided_by_id,
        decision_note=item.decision_note,
        created_at=item.created_at,
        decided_at=item.decided_at,
    )


def _primary_grant(own: list[RoleGrant], now: datetime) -> RoleGrant | None:
    live = [g for g in own if grant_facts(g).is_live(now)]
    return min(live, key=lambda g: (g.valid_from, g.created_at, g.id), default=None)


def _page(request: HttpRequest) -> Page:
    query = parse_query(request, s.PageQuery)
    return Page(offset=query.offset, limit=query.limit)


@endpoint(EndpointSpec("getMe", "The signed-in account, its grants and the current session.", "account", s.MeResponse))
@require_authenticated
def me(request: HttpRequest) -> JsonResponse:
    user = current_user(request)
    session_key = request.session.session_key or ""
    now = timezone.now()
    with rls_transaction(actor_context(request)):
        own = list(RoleGrant.objects.filter(user=user, revoked_at__isnull=True).order_by("created_at", "id"))
        current = sessions.find_session(session_key) if session_key else None
    primary = _primary_grant(own, now)
    return respond(
        s.MeResponse(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            member_id=user.member_id,
            must_enroll_mfa=user.must_enroll_mfa,
            requires_passkey=user.requires_passkey,
            mfa_enrolled_at=user.mfa_enrolled_at,
            grants=_grants(own),
            primary_grant_id=primary.id if primary else None,
            session=_session(current, session_key) if current else None,
        )
    )


@endpoint(EndpointSpec("listSessions", "Active sessions of the signed-in account.", "sessions", s.SessionListResponse))
@require_authenticated
def list_sessions(request: HttpRequest) -> JsonResponse:
    user = current_user(request)
    session_key = request.session.session_key or ""
    with rls_transaction(actor_context(request)):
        items = sessions.list_active_sessions(user, now=timezone.now())
    return respond(s.SessionListResponse(items=[_session(item, session_key) for item in items]))


@endpoint(EndpointSpec("revokeSession", "Sign out one of your sessions.", "sessions", None, status=204, errors=(404,)))
@require_authenticated
def revoke_session(request: HttpRequest, session_id: uuid.UUID) -> HttpResponse:
    with rls_transaction(actor_context(request)):
        sessions.revoke_session(current_user(request), session_id, now=timezone.now())
    return HttpResponse(status=204)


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


def _latest_mfa_at(request: HttpRequest) -> datetime | None:
    stamps = [
        record.get("at")
        for record in get_authentication_records(request, current_user(request))
        if record.get("method") == "mfa"
    ]
    numeric = [float(stamp) for stamp in stamps if isinstance(stamp, int | float)]
    return datetime.fromtimestamp(max(numeric), tz=UTC) if numeric else None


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
    """Proof is an MFA check passed in this session within the last five minutes
    (POST /api/v1/auth/2fa/reauthenticate or a passkey reauthentication)."""
    parse_body(request, s.EmptyRequest)
    now = timezone.now()
    verified_at = _latest_mfa_at(request)
    if verified_at is None or not timedelta(0) <= now - verified_at <= STEP_UP_WINDOW:
        raise StepUpRequiredError("Confirm with your authenticator first, then try again.")
    session_key = request.session.session_key or ""
    with rls_transaction(actor_context(request)):
        session = sessions.find_session(session_key) if session_key else None
        if session is None:
            raise StepUpRequiredError("This session is not recognised. Sign in again.")
        sessions.mark_step_up_verified(session, verified_at)
    return respond(s.StepUpResponse(verified_at=verified_at, expires_at=verified_at + STEP_UP_WINDOW))


@endpoint(
    EndpointSpec(
        "listInvitations", "Invitations, newest first.", "invitations", s.InvitationListResponse, query=s.PageQuery
    )
)
@require_authenticated
@require_policy(Action.ACCESS_VIEW)
def list_invitations(request: HttpRequest) -> JsonResponse:
    items = invitations.list_invitations(current_user(request), _page(request))
    return respond(s.InvitationListResponse(items=_invitations(items)))


@endpoint(
    EndpointSpec(
        "createInvitation",
        "Invite a person; the link is emailed to them and never returned here.",
        "invitations",
        s.InvitationResponse,
        status=201,
        request=s.InvitationCreate,
        errors=(409,),
    )
)
@require_authenticated
@require_policy(Action.ACCESS_INVITE)
@require_step_up_mfa()
@idempotent_endpoint
def create_invitation(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.InvitationCreate)
    issued = invitations.issue_invitation(
        current_user(request),
        invitations.InvitationRequest(
            email=body.email,
            intended_role=body.intended_role,
            scope_type=body.scope_type,
            scope_id=body.scope_id,
            scope_ref=body.scope_ref,
            include_descendants=body.include_descendants,
            sensitivity_tier=body.sensitivity_tier,
            ttl=timedelta(hours=body.expires_in_hours),
            reason=body.reason,
        ),
    )
    return respond(_invitations([issued.invitation])[0], status=201)


@endpoint(
    EndpointSpec(
        "acceptInvitation",
        "Redeem an invitation once, set a password and create the account.",
        "invitations",
        s.AcceptedInvitationResponse,
        status=201,
        request=s.InvitationAccept,
        errors=(429,),
    )
)
def accept_invitation(request: HttpRequest) -> JsonResponse:
    if not check_rate_limit(f"invitation-accept:{hash_ip(extract_client_ip(request))}", ACCEPT_LIMIT_PER_HOUR, 3600):
        raise RateLimitError("Too many attempts. Try again later.")
    body = parse_body(request, s.InvitationAccept)
    user = invitations.accept_invitation(body.token, body.password, display_name=body.display_name)
    return respond(
        s.AcceptedInvitationResponse(user_id=user.id, email=user.email, must_enroll_mfa=user.must_enroll_mfa),
        status=201,
    )


@endpoint(
    EndpointSpec(
        "revokeInvitation",
        "Revoke an unused invitation.",
        "invitations",
        s.InvitationResponse,
        request=s.EmptyRequest,
        errors=(404, 409),
    )
)
@require_authenticated
@require_policy(Action.ACCESS_REVOKE)
@require_step_up_mfa()
@idempotent_endpoint
def revoke_invitation(request: HttpRequest, invitation_id: uuid.UUID) -> JsonResponse:
    parse_body(request, s.EmptyRequest)
    return respond(_invitations([invitations.revoke_invitation(current_user(request), invitation_id)])[0])


@endpoint(EndpointSpec("listGrants", "Role grants, newest first.", "grants", s.GrantListResponse, query=s.GrantQuery))
@require_authenticated
@require_policy(Action.ACCESS_VIEW)
def list_grants(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.GrantQuery)
    items = grants.list_grants(
        current_user(request), Page(offset=query.offset, limit=query.limit), user_id=query.user_id
    )
    return respond(s.GrantListResponse(items=_grants(items)))


@endpoint(
    EndpointSpec(
        "createGrant",
        "Assign a role to another person in a scope.",
        "grants",
        s.GrantResponse,
        status=201,
        request=s.GrantCreate,
        errors=(404, 409),
    )
)
@require_authenticated
@require_policy(Action.ACCESS_GRANT)
@require_step_up_mfa()
@idempotent_endpoint
def create_grant(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.GrantCreate)
    grant = grants.grant_role(
        current_user(request),
        grants.GrantRequest(
            user_id=body.user_id,
            role=body.role,
            scope_type=body.scope_type,
            scope_id=body.scope_id,
            scope_ref=body.scope_ref,
            include_descendants=body.include_descendants,
            sensitivity_tier=body.sensitivity_tier,
            has_safeguarding_grant=body.has_safeguarding_grant,
            valid_until=body.valid_until,
            reason=body.reason,
        ),
    )
    return respond(_grants([grant])[0], status=201)


@endpoint(
    EndpointSpec(
        "revokeGrant",
        "Revoke a role grant; the holder's sessions end at their next request.",
        "grants",
        s.GrantResponse,
        request=s.RevokeRequest,
        errors=(404, 409),
    )
)
@require_authenticated
@require_policy(Action.ACCESS_REVOKE)
@require_step_up_mfa()
@idempotent_endpoint
def revoke_grant(request: HttpRequest, grant_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.RevokeRequest)
    return respond(_grants([grants.revoke_role_grant(current_user(request), grant_id, body.reason)])[0])


@endpoint(
    EndpointSpec(
        "listMfaRecoveries",
        "MFA recovery requests, newest first.",
        "mfa-recovery",
        s.RecoveryListResponse,
        query=s.PageQuery,
    )
)
@require_authenticated
@require_policy(Action.MFA_RECOVERY_REQUEST)
def list_recoveries(request: HttpRequest) -> JsonResponse:
    items = recovery.list_mfa_recoveries(current_user(request), _page(request))
    return respond(s.RecoveryListResponse(items=[_recovery(item) for item in items]))


@endpoint(
    EndpointSpec(
        "createMfaRecovery",
        "Open an MFA recovery for an account; a second administrator must approve it.",
        "mfa-recovery",
        s.RecoveryResponse,
        status=201,
        request=s.RecoveryCreate,
        errors=(404, 409),
    )
)
@require_authenticated
@require_policy(Action.MFA_RECOVERY_REQUEST)
@require_step_up_mfa()
@idempotent_endpoint
def create_recovery(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.RecoveryCreate)
    item = recovery.request_mfa_recovery(current_user(request), body.user_id, body.reason)
    return respond(_recovery(item), status=201)


@endpoint(
    EndpointSpec(
        "approveMfaRecovery",
        "Approve and carry out a recovery: authenticators are removed and every session ends.",
        "mfa-recovery",
        s.RecoveryResponse,
        request=s.EmptyRequest,
        errors=(404, 409),
    )
)
@require_authenticated
@require_policy(Action.MFA_RECOVERY_DECIDE)
@require_step_up_mfa()
@idempotent_endpoint
def approve_recovery(request: HttpRequest, request_id: uuid.UUID) -> JsonResponse:
    parse_body(request, s.EmptyRequest)
    return respond(_recovery(recovery.approve_and_complete_mfa_recovery(current_user(request), request_id)))


@endpoint(
    EndpointSpec(
        "rejectMfaRecovery",
        "Reject a pending recovery.",
        "mfa-recovery",
        s.RecoveryResponse,
        request=s.EmptyRequest,
        errors=(404, 409),
    )
)
@require_authenticated
@require_policy(Action.MFA_RECOVERY_DECIDE)
@require_step_up_mfa()
@idempotent_endpoint
def reject_recovery(request: HttpRequest, request_id: uuid.UUID) -> JsonResponse:
    parse_body(request, s.EmptyRequest)
    return respond(_recovery(recovery.reject_mfa_recovery(current_user(request), request_id)))


@endpoint(
    EndpointSpec(
        "createAccessRequest",
        "Ask for access you were refused, or for a lapsed grant to be renewed.",
        "access-requests",
        s.AccessRequestResponse,
        status=201,
        request=s.AccessRequestCreate,
        errors=(409, 429),
    )
)
@require_authenticated
@idempotent_endpoint
def create_access_request(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.AccessRequestCreate)
    item = access_requests.submit_access_request(
        current_user(request),
        access_requests.AccessRequestSubmission(
            kind=AccessRequest.Kind(body.kind), reason=body.reason, path=body.path, refusal=body.refusal
        ),
    )
    return respond(_access_request(item), status=201)


@endpoint(
    EndpointSpec(
        "listMyAccessRequests",
        "Your own access requests, newest first.",
        "access-requests",
        s.AccessRequestListResponse,
        query=s.PageQuery,
    )
)
@require_authenticated
def list_my_access_requests(request: HttpRequest) -> JsonResponse:
    items = access_requests.list_own_access_requests(current_user(request), _page(request))
    return respond(s.AccessRequestListResponse(items=[_access_request(item) for item in items]))


@endpoint(
    EndpointSpec(
        "listAccessRequests",
        "Access requests, newest first.",
        "access-requests",
        s.AccessRequestListResponse,
        query=s.AccessRequestQuery,
    )
)
@require_authenticated
@require_policy(Action.ACCESS_REQUEST_DECIDE)
def list_access_requests(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.AccessRequestQuery)
    items = access_requests.list_access_requests(
        current_user(request),
        Page(offset=query.offset, limit=query.limit),
        status=AccessRequest.Status(query.status) if query.status else None,
    )
    return respond(s.AccessRequestListResponse(items=[_access_request(item) for item in items]))


@endpoint(
    EndpointSpec(
        "resolveAccessRequest",
        "Close a request as handled; any grant is made separately.",
        "access-requests",
        s.AccessRequestResponse,
        request=s.DecisionRequest,
        errors=(404, 409),
    )
)
@require_authenticated
@require_policy(Action.ACCESS_REQUEST_DECIDE)
@require_step_up_mfa()
@idempotent_endpoint
def resolve_access_request(request: HttpRequest, request_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.DecisionRequest)
    return respond(
        _access_request(access_requests.resolve_access_request(current_user(request), request_id, body.note))
    )


@endpoint(
    EndpointSpec(
        "declineAccessRequest",
        "Decline a request.",
        "access-requests",
        s.AccessRequestResponse,
        request=s.DecisionRequest,
        errors=(404, 409),
    )
)
@require_authenticated
@require_policy(Action.ACCESS_REQUEST_DECIDE)
@require_step_up_mfa()
@idempotent_endpoint
def decline_access_request(request: HttpRequest, request_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.DecisionRequest)
    return respond(
        _access_request(access_requests.decline_access_request(current_user(request), request_id, body.note))
    )


@endpoint(
    EndpointSpec(
        "listScopes", "Registered events, schools and retreats.", "scopes", s.ScopeListResponse, query=s.ScopeQuery
    )
)
@require_authenticated
@require_policy(Action.ACCESS_VIEW)
def list_scopes(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.ScopeQuery)
    items = scopes.list_scopes(
        current_user(request),
        Page(offset=query.offset, limit=query.limit),
        kind=query.kind,
        parent_id=query.parent_id,
    )
    return respond(s.ScopeListResponse(items=[_scope(item) for item in items]))


@endpoint(
    EndpointSpec(
        "registerScope",
        "Register an event or school, or a retreat day or session under an event.",
        "scopes",
        s.ScopeResponse,
        status=201,
        request=s.ScopeCreate,
        errors=(404, 409),
    )
)
@require_authenticated
@require_policy(Action.ACCESS_SCOPE_MANAGE)
@require_step_up_mfa()
@idempotent_endpoint
def register_scope(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.ScopeCreate)
    node = scopes.register_scope(current_user(request), body.kind, body.name, parent_id=body.parent_id)
    return respond(_scope(node), status=201)

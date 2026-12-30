"""Invitations."""

from __future__ import annotations

import uuid
from datetime import timedelta

from django.http import HttpRequest, JsonResponse

from apps.identity.api import schemas as s
from apps.identity.api.decorators import (
    current_user,
    idempotent_endpoint,
    rate_limited,
    require_authenticated,
    require_policy,
    require_step_up_mfa,
)
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, respond
from apps.identity.api.views.common import HOUR, client_key, page_of
from apps.identity.domain.policy import Action
from apps.identity.domain.roles import Role, ScopeType, SensitivityTier
from apps.identity.http.compartment import own_account_only
from apps.identity.models import Invitation
from apps.identity.services import invitations, scopes
from apps.identity.services.notices import EmailState, invitation_email_states

ACCEPT_LIMIT_PER_HOUR = 10


def invitation_response(
    invitation: Invitation, parents: dict[uuid.UUID, scopes.ParentEvent], email_state: EmailState | None
) -> s.InvitationResponse:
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
        grant_valid_days=invitation.grant_valid_days,
        invited_by_id=invitation.invited_by_id,
        created_at=invitation.created_at,
        expires_at=invitation.expires_at,
        consumed_at=invitation.consumed_at,
        revoked_at=invitation.revoked_at,
        email_state=email_state,
    )


def invitation_responses(items: list[Invitation]) -> list[s.InvitationResponse]:
    parents = scopes.parent_events(item.scope_id for item in items)
    emails = invitation_email_states(item.pk for item in items)
    return [invitation_response(item, parents, emails.get(item.pk)) for item in items]


@endpoint(
    EndpointSpec(
        "listInvitations", "Invitations, newest first.", "invitations", s.InvitationListResponse, query=s.PageQuery
    )
)
@require_authenticated
@require_policy(Action.ACCESS_VIEW)
def list_invitations(request: HttpRequest) -> JsonResponse:
    page = invitations.list_invitations(current_user(request), page_of(request))
    return respond(s.InvitationListResponse(items=invitation_responses(page.items), next_offset=page.next_offset))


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
            grant_valid_days=body.grant_valid_days,
            reason=body.reason,
        ),
    )
    return respond(invitation_responses([issued.invitation])[0], status=201)


@own_account_only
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
@rate_limited("invitation-accept", ACCEPT_LIMIT_PER_HOUR, HOUR, client_key)
def accept_invitation(request: HttpRequest) -> JsonResponse:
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
    return respond(invitation_responses([invitations.revoke_invitation(current_user(request), invitation_id)])[0])

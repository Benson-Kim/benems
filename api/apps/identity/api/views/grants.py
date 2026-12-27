"""Role grants."""

from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse

from apps.identity.api import schemas as s
from apps.identity.api.decorators import (
    current_user,
    idempotent_endpoint,
    require_authenticated,
    require_policy,
    require_step_up_mfa,
)
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.domain.policy import Action
from apps.identity.domain.roles import Role, ScopeType, SensitivityTier
from apps.identity.models import RoleGrant
from apps.identity.services import grants, scopes
from apps.platform.services.paging import Page


def grant_response(grant: RoleGrant, parents: dict[uuid.UUID, scopes.ParentEvent]) -> s.GrantResponse:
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
        is_resource_pinned=grant.is_resource_pinned,
        valid_from=grant.valid_from,
        valid_until=grant.valid_until,
        approved_by_id=grant.approved_by_id,
        revoked_at=grant.revoked_at,
        created_at=grant.created_at,
    )


def grant_responses(items: list[RoleGrant]) -> list[s.GrantResponse]:
    parents = scopes.parent_events(item.scope_id for item in items)
    return [grant_response(item, parents) for item in items]


@endpoint(EndpointSpec("listGrants", "Role grants, newest first.", "grants", s.GrantListResponse, query=s.GrantQuery))
@require_authenticated
@require_policy(Action.ACCESS_VIEW)
def list_grants(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.GrantQuery)
    page = grants.list_grants(
        current_user(request), Page(offset=query.offset, limit=query.limit), user_id=query.user_id
    )
    return respond(s.GrantListResponse(items=grant_responses(page.items), next_offset=page.next_offset))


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
    return respond(grant_responses([grant])[0], status=201)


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
    return respond(grant_responses([grants.revoke_role_grant(current_user(request), grant_id, body.reason)])[0])

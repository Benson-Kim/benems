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
from apps.identity.models import AppUser, RoleGrant
from apps.identity.services import account_names, grants, scopes
from apps.platform.services.paging import Page


def grant_response(
    grant: RoleGrant, parents: dict[uuid.UUID, scopes.ParentEvent], *, with_email: bool
) -> s.GrantResponse:
    parent = parents.get(grant.scope_id) if grant.scope_id else None
    return s.GrantResponse(
        id=grant.id,
        user_id=grant.user_id,
        user_name=grant.user.display_name,
        user_email=grant.user.email if with_email else None,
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


def _for_reader(reader: AppUser, items: list[RoleGrant]) -> list[s.GrantResponse]:
    return grant_responses(items, with_email=account_names.reads_emails(reader))


def grant_responses(items: list[RoleGrant], *, with_email: bool) -> list[s.GrantResponse]:
    parents = scopes.parent_events(item.scope_id for item in items)
    return [grant_response(item, parents, with_email=with_email) for item in items]


@endpoint(EndpointSpec("listGrants", "Role grants, newest first.", "grants", s.GrantListResponse, query=s.GrantQuery))
@require_authenticated
@require_policy(Action.ACCESS_VIEW)
def list_grants(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.GrantQuery)
    reader = current_user(request)
    page = grants.list_grants(reader, Page(offset=query.offset, limit=query.limit), user_id=query.user_id)
    return respond(s.GrantListResponse(items=_for_reader(reader, page.items), next_offset=page.next_offset))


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
    return respond(_for_reader(current_user(request), [grant])[0], status=201)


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
    revoker = current_user(request)
    grant = grants.revoke_role_grant(revoker, grant_id, body.reason)
    return respond(_for_reader(revoker, [grant])[0])

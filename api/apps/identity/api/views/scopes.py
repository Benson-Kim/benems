"""Registered events, schools and retreats."""

from __future__ import annotations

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
from apps.identity.domain.roles import ScopeType
from apps.identity.models import ScopeNode
from apps.identity.services import scopes
from apps.platform.services.paging import Page


def scope_response(node: ScopeNode) -> s.ScopeResponse:
    return s.ScopeResponse(
        id=node.id,
        kind=ScopeType(node.kind),
        name=node.name,
        parent_id=node.parent_id,
        parent_name=node.parent.name if node.parent else "",
        created_at=node.created_at,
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
    page = scopes.list_scopes(
        current_user(request),
        Page(offset=query.offset, limit=query.limit),
        kind=query.kind,
        parent_id=query.parent_id,
    )
    return respond(
        s.ScopeListResponse(
            items=[scope_response(item) for item in page.items],
            next_offset=page.next_offset,
        )
    )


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
    return respond(scope_response(node), status=201)

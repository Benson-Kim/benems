"""Requests for access."""

from __future__ import annotations

import uuid
from typing import cast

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
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.api.views.common import HOUR, page_of, requester_key
from apps.identity.domain.policy import Action
from apps.identity.http.compartment import own_account_only
from apps.identity.models import AccessRequest
from apps.identity.services import access_requests
from apps.platform.services.paging import Page

ACCESS_REQUESTS_PER_HOUR = 5


def access_request_response(item: AccessRequest) -> s.AccessRequestResponse:
    return s.AccessRequestResponse(
        id=item.id,
        requester_id=item.requester_id,
        requester_name=item.requester.display_name,
        requester_email=item.requester.email,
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


@own_account_only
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
@rate_limited("access-request", ACCESS_REQUESTS_PER_HOUR, HOUR, requester_key)
@idempotent_endpoint
def create_access_request(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.AccessRequestCreate)
    item = access_requests.submit_access_request(
        current_user(request),
        access_requests.AccessRequestSubmission(
            kind=AccessRequest.Kind(body.kind), reason=body.reason, path=body.path, refusal=body.refusal
        ),
    )
    return respond(access_request_response(item), status=201)


@own_account_only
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
    page = access_requests.list_own_access_requests(current_user(request), page_of(request))
    return respond(
        s.AccessRequestListResponse(
            items=[access_request_response(item) for item in page.items],
            next_offset=page.next_offset,
        )
    )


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
    page = access_requests.list_access_requests(
        current_user(request),
        Page(offset=query.offset, limit=query.limit),
        status=AccessRequest.Status(query.status) if query.status else None,
    )
    return respond(
        s.AccessRequestListResponse(
            items=[access_request_response(item) for item in page.items],
            next_offset=page.next_offset,
        )
    )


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
        access_request_response(access_requests.resolve_access_request(current_user(request), request_id, body.note))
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
        access_request_response(access_requests.decline_access_request(current_user(request), request_id, body.note))
    )

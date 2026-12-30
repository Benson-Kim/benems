from __future__ import annotations

import uuid
from typing import cast

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery, EmptyRequest
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match
from apps.workspaces.api import schemas as s
from apps.workspaces.api.views.coordination import window_response
from apps.workspaces.api.views.governance import motion_response
from apps.workspaces.domain.sharing import AccessMode, LinkKind, PinnableType, ResourceType
from apps.workspaces.services import collaborations

TAG = "committee-collaboration"


def _link(view: collaborations.LinkView) -> s.LinkResponse:
    row = view.link
    return s.LinkResponse(
        id=row.id,
        version=row.version,
        link_type=LinkKind(row.link_type),
        source_committee_id=row.source_committee_id,
        source_name=view.source_name,
        target_committee_id=row.target_committee_id,
        target_name=view.target_name,
        resource_type=ResourceType(row.resource_type) if row.resource_type else None,
        resource_id=row.resource_id,
        purpose=row.purpose,
        status=cast(s.LinkState, view.status),
        proposed_by_id=row.proposed_by_id,
        approved_by_source_id=row.approved_by_source_id,
        accepted_by_target_id=row.accepted_by_target_id,
        expires_at=row.expires_at,
        revoked_at=row.revoked_at,
        revocation_reason=row.revocation_reason,
        motion=motion_response(view.motion) if view.motion else None,
        window=window_response(view.window) if view.window else None,
        record_title=view.record_title,
        created_at=row.created_at,
    )


def _respond(view: collaborations.LinkView, status: int = 200) -> JsonResponse:
    return versioned_response(_link(view), view.link.version, status)


def _read(request: HttpRequest, link_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return _respond(collaborations.get_link(current_user(request), link_id, now=timezone.now()))


@reads(
    Action.COLLABORATION_VIEW,
    EndpointSpec(
        "listCollaborationLinks",
        "What your committee shows to others and what others show to it, newest first.",
        TAG,
        s.LinkPage,
        query=CursorQuery,
    ),
)
def list_links(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = collaborations.list_links(current_user(request), cursor=query.cursor, limit=query.limit, now=timezone.now())
    return respond(s.LinkPage(items=[_link(view) for view in page.items], next_cursor=page.next_cursor))


@writes(
    Action.COLLABORATION_MANAGE,
    EndpointSpec(
        "proposeCollaborationLink",
        "Propose to show one record of your committee to one other committee. Two more people must agree.",
        TAG,
        s.LinkResponse,
        status=201,
        request=s.LinkCreate,
        errors=(404, 409),
    ),
    recall=_read,
)
def propose_link(request: HttpRequest) -> JsonResponse:
    proposal = collaborations.LinkProposal(**dict(parse_body(request, s.LinkCreate)))
    return _respond(collaborations.propose_link(current_user(request), proposal, now=timezone.now()), 201)


@reads(
    Action.COLLABORATION_VIEW,
    EndpointSpec("getCollaborationLink", "One shared record or agreement.", TAG, s.LinkResponse, errors=(404,)),
    etag=True,
)
def get_link(request: HttpRequest, link_id: uuid.UUID) -> JsonResponse:
    return _read(request, link_id)


@writes(
    Action.COLLABORATION_MANAGE,
    EndpointSpec(
        "approveCollaborationSource",
        "Approve a proposal for the committee that owns the record.",
        TAG,
        s.LinkResponse,
        request=EmptyRequest,
        errors=(404, 409),
    ),
    recall=_read,
    versioned=True,
    step_up=True,
)
def approve_source(request: HttpRequest, link_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return _respond(
        collaborations.approve_source(current_user(request), link_id, expected=if_match(request), now=timezone.now())
    )


@writes(
    Action.COLLABORATION_MANAGE,
    EndpointSpec(
        "acceptCollaborationTarget",
        "Accept an approved proposal for the committee that receives it, which opens the record to it.",
        TAG,
        s.LinkResponse,
        request=EmptyRequest,
        errors=(404, 409),
    ),
    recall=_read,
    versioned=True,
    step_up=True,
)
def accept_target(request: HttpRequest, link_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return _respond(
        collaborations.accept_target(current_user(request), link_id, expected=if_match(request), now=timezone.now())
    )


@writes(
    Action.COLLABORATION_MANAGE,
    EndpointSpec(
        "revokeCollaborationLink",
        "End it at once. Either committee can, without the other.",
        TAG,
        s.LinkResponse,
        request=s.LinkRevoke,
        errors=(404, 409),
    ),
    recall=_read,
)
def revoke_link(request: HttpRequest, link_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, s.LinkRevoke).reason
    return _respond(collaborations.revoke_link(current_user(request), link_id, reason, now=timezone.now()))


def _pin(item: collaborations.GuestPin) -> s.GuestPinResponse:
    row = item.pin
    return s.GuestPinResponse(
        id=row.id,
        workspace_id=row.workspace_id,
        user_id=item.guest_id,
        name=item.name,
        resource_type=PinnableType(row.resource_type),
        resource_id=row.resource_id,
        access_mode=AccessMode(row.access_mode),
        valid_until=item.until,
        created_at=row.created_at,
        revoked_at=row.revoked_at,
    )


def _read_pin(request: HttpRequest, pin_id: uuid.UUID, /, workspace_id: uuid.UUID, **_: object) -> JsonResponse:
    return respond(_pin(collaborations.get_pin(current_user(request), workspace_id, pin_id, now=timezone.now())))


@reads(
    Action.WORKSPACE_VIEW,
    EndpointSpec(
        "listGuestPins", "Guests of a committee and the records open to them.", TAG, s.GuestPinList, errors=(404,)
    ),
)
def list_pins(request: HttpRequest, workspace_id: uuid.UUID) -> JsonResponse:
    found = collaborations.list_pins(current_user(request), workspace_id, now=timezone.now())
    return respond(s.GuestPinList(items=[_pin(item) for item in found]))


@writes(
    Action.WORKSPACE_APPOINT,
    EndpointSpec(
        "pinRecordForGuest",
        "Let someone outside the committee open one record. Only the chair can.",
        TAG,
        s.GuestPinResponse,
        status=201,
        request=s.GuestPinCreate,
        errors=(404, 409),
    ),
    recall=_read_pin,
    step_up=True,
)
def create_pin(request: HttpRequest, workspace_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.GuestPinCreate)
    item = collaborations.pin_for_guest(
        current_user(request),
        workspace_id,
        guest_id=body.user_id,
        resource_type=body.resource_type,
        resource_id=body.resource_id,
        access_mode=body.access_mode,
        days=body.days,
        now=timezone.now(),
    )
    return respond(_pin(item), status=201)


@writes(
    Action.WORKSPACE_APPOINT,
    EndpointSpec(
        "revokeGuestPin",
        "Close a record to a guest. Their access ends with the last one.",
        TAG,
        s.GuestPinResponse,
        request=EmptyRequest,
        errors=(404, 409),
    ),
    recall=_read_pin,
    step_up=True,
)
def revoke_pin(request: HttpRequest, workspace_id: uuid.UUID, pin_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return respond(_pin(collaborations.unpin_guest(current_user(request), workspace_id, pin_id, now=timezone.now())))


@reads(
    Action.WORKSPACE_VIEW_PINNED,
    EndpointSpec("listPinnedRecords", "The records a committee opened to you as a guest.", TAG, s.PinnedRecordList),
)
def list_pinned_records(request: HttpRequest) -> JsonResponse:
    found = collaborations.pinned_records(current_user(request), now=timezone.now())
    return respond(
        s.PinnedRecordList(
            items=[
                s.PinnedRecordResponse(
                    id=item.pin.id,
                    workspace_name=item.workspace_name,
                    access_mode=AccessMode(item.pin.access_mode),
                    valid_until=item.until,
                    motion=motion_response(item.motion) if item.motion else None,
                    window=window_response(item.window) if item.window else None,
                )
                for item in found
            ]
        )
    )

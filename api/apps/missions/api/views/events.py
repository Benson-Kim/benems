from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse

from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import ArchiveRequest, in_actor_transaction, reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import EmptyRequest
from apps.identity.domain.policy import Action
from apps.missions.api import schemas as s
from apps.missions.api.drafts import event_draft
from apps.missions.api.presenters import event_response
from apps.missions.selectors import events as selectors
from apps.missions.services import events
from apps.platform.http.etag import if_match


@in_actor_transaction
def _read_event(request: HttpRequest, event_id: uuid.UUID, /, **_: object) -> JsonResponse:
    event = selectors.get_event(current_user(request), event_id)
    return versioned_response(event_response(event), event.version)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec("listEvents", "Events you can see, newest first.", "events", s.EventListResponse, query=s.EventQuery),
    sensitive=False,
)
@in_actor_transaction
def list_events(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.EventQuery)
    page = selectors.list_events(
        current_user(request),
        cursor=query.cursor,
        limit=query.limit,
        type=query.type,
        phase=query.phase,
        archived=query.archived,
    )
    return respond(
        s.EventListResponse(items=[event_response(item) for item in page.items], next_cursor=page.next_cursor)
    )


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "createEvent",
        "Create an event and register it as a scope for access grants. Create a mission trip as a mission.",
        "events",
        s.EventResponse,
        status=201,
        request=s.EventCreate,
    ),
    recall=_read_event,
    sensitive=False,
)
def create_event(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.EventCreate)
    event = events.create_event(current_user(request), event_draft(body, body.type))
    return versioned_response(event_response(event), event.version, status=201)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec("getEvent", "One event.", "events", s.EventResponse, errors=(404,)),
    etag=True,
    sensitive=False,
)
def get_event(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    return _read_event(request, event_id)


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "updateEvent",
        "Change an event. Cancelling it releases its facilitators.",
        "events",
        s.EventResponse,
        request=s.EventUpdate,
        errors=(404,),
    ),
    recall=_read_event,
    versioned=True,
    sensitive=False,
)
def update_event(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.EventUpdate)
    event = events.update_event(current_user(request), event_id, body.sent(), if_match(request))
    return versioned_response(event_response(event), event.version)


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "archiveEvent",
        "Archive an event and release its facilitators.",
        "events",
        s.EventResponse,
        request=ArchiveRequest,
        errors=(404,),
    ),
    recall=_read_event,
    versioned=True,
    sensitive=False,
)
def archive_event(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, ArchiveRequest)
    event = events.archive_event(current_user(request), event_id, body.reason, if_match(request))
    return versioned_response(event_response(event), event.version)


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "restoreEvent",
        "Restore an archived event.",
        "events",
        s.EventResponse,
        request=EmptyRequest,
        errors=(404,),
    ),
    recall=_read_event,
    versioned=True,
    sensitive=False,
)
def restore_event(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    event = events.restore_event(current_user(request), event_id, if_match(request))
    return versioned_response(event_response(event), event.version)

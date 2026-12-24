from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse

from apps.identity.api.decorators import current_user
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import EmptyRequest
from apps.identity.domain.policy import Action
from apps.missions.api import schemas as s
from apps.missions.api.drafts import event_draft
from apps.missions.api.presenters import event_response
from apps.missions.selectors import events as selectors
from apps.missions.services import events
from apps.platform.api.compose import reads, respond_versioned, writes
from apps.platform.http.etag import if_match


@reads(
    EndpointSpec("listEvents", "Events you can see, newest first.", "events", s.EventListResponse, query=s.EventQuery),
    Action.EVENT_VIEW,
)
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
    EndpointSpec(
        "createEvent",
        "Create an event and register it as a scope for access grants. Create a mission trip as a mission.",
        "events",
        s.EventResponse,
        status=201,
        request=s.EventCreate,
    ),
    Action.EVENT_EDIT,
    find=selectors.get_event,
)
def create_event(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.EventCreate)
    event = events.create_event(current_user(request), event_draft(body, body.type))
    return respond_versioned(event_response(event), event.version, status=201)


@reads(EndpointSpec("getEvent", "One event.", "events", s.EventResponse, errors=(404,)), Action.EVENT_VIEW, etag=True)
def get_event(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    event = selectors.get_event(current_user(request), event_id)
    return respond_versioned(event_response(event), event.version)


@writes(
    EndpointSpec(
        "updateEvent",
        "Change an event. Cancelling it releases its facilitators.",
        "events",
        s.EventResponse,
        request=s.EventUpdate,
        errors=(404,),
    ),
    Action.EVENT_EDIT,
    find=selectors.get_event,
    if_match=True,
)
def update_event(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.EventUpdate)
    event = events.update_event(current_user(request), event_id, body.changes(), if_match(request))
    return respond_versioned(event_response(event), event.version)


@writes(
    EndpointSpec(
        "archiveEvent",
        "Archive an event and release its facilitators.",
        "events",
        s.EventResponse,
        request=s.EventArchive,
        errors=(404,),
    ),
    Action.EVENT_EDIT,
    find=selectors.get_event,
    if_match=True,
)
def archive_event(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.EventArchive)
    event = events.archive_event(current_user(request), event_id, body.reason, if_match(request))
    return respond_versioned(event_response(event), event.version)


@writes(
    EndpointSpec(
        "restoreEvent",
        "Restore an archived event.",
        "events",
        s.EventResponse,
        request=EmptyRequest,
        errors=(404,),
    ),
    Action.EVENT_EDIT,
    find=selectors.get_event,
    if_match=True,
)
def restore_event(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    event = events.restore_event(current_user(request), event_id, if_match(request))
    return respond_versioned(event_response(event), event.version)

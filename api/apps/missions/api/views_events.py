from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import ArchiveRequest, reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery, EmptyRequest
from apps.identity.domain.policy import Action
from apps.missions.api import presenters
from apps.missions.api.common import TAG, WRITES, page_of
from apps.missions.api.schemas import events as s
from apps.missions.selectors import queries
from apps.missions.services import events, logistics, participants
from apps.platform.http.etag import if_match


def _event(request: HttpRequest, event_id: uuid.UUID, /, *, status: int = 200, **_: object) -> JsonResponse:
    view = queries.get_event(current_user(request), event_id, now=timezone.now())
    return versioned_response(presenters.event(view), view.event.version, status)


@reads(Action.EVENT_VIEW, EndpointSpec("listEvents", "Events, newest first.", TAG, s.EventPage, query=s.EventQuery))
def list_events(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.EventQuery)
    filters = queries.EventFilters(**query.model_dump(exclude={"cursor", "limit"}))
    page = queries.list_events(current_user(request), filters, page_of(query), now=timezone.now())
    return respond(s.EventPage(items=[presenters.event(one) for one in page.items], next_cursor=page.next_cursor))


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "createEvent",
        "Create an event of its own, or another activity of a mission trip.",
        TAG,
        s.EventResponse,
        status=201,
        request=s.EventCreate,
        errors=(404, 409),
    ),
    recall=_event,
    limit=WRITES,
)
def create_event(request: HttpRequest) -> JsonResponse:
    new = events.NewEvent(**dict(parse_body(request, s.EventCreate)))
    return _event(request, events.create_event(current_user(request), new, now=timezone.now()).pk, status=201)


@reads(Action.EVENT_VIEW, EndpointSpec("getEvent", "One event.", TAG, s.EventResponse, errors=(404,)), etag=True)
def get_event(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    return _event(request, event_id)


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "updateEvent",
        "Change an event's details. Its phase moves only through a transition.",
        TAG,
        s.EventResponse,
        request=s.EventUpdate,
        errors=(404, 409),
    ),
    recall=_event,
    versioned=True,
    limit=WRITES,
)
def update_event(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    changes = parse_body(request, s.EventUpdate).sent()
    events.change_event(current_user(request), event_id, changes, if_match(request), now=timezone.now())
    return _event(request, event_id)


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "transitionEvent",
        "Plan, confirm, start, complete, cancel or reopen an event. What is still missing comes back in unmet.",
        TAG,
        s.EventResponse,
        request=s.EventTransition,
        errors=(404, 409),
    ),
    recall=_event,
    versioned=True,
    limit=WRITES,
)
def transition_event(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    command = parse_body(request, s.EventTransition).command
    events.transition_event(current_user(request), event_id, command, if_match(request), now=timezone.now())
    return _event(request, event_id)


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "archiveEvent",
        "Archive an event that is a draft, completed or cancelled.",
        TAG,
        s.EventResponse,
        request=ArchiveRequest,
        errors=(404, 409),
    ),
    recall=_event,
    versioned=True,
    limit=WRITES,
)
def archive_event(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, ArchiveRequest).reason
    events.archive_event(current_user(request), event_id, reason, if_match(request), now=timezone.now())
    return _event(request, event_id)


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "restoreEvent",
        "Restore an archived event.",
        TAG,
        s.EventResponse,
        request=EmptyRequest,
        errors=(404, 409),
    ),
    recall=_event,
    versioned=True,
    limit=WRITES,
)
def restore_event(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    events.restore_event(current_user(request), event_id, if_match(request), now=timezone.now())
    return _event(request, event_id)


@reads(
    Action.EVENT_EDIT,
    EndpointSpec(
        "listEventSchools",
        "The names of the schools to choose from.",
        TAG,
        s.SchoolOptionPage,
        query=s.SchoolOptionQuery,
    ),
    sensitive=False,
)
def list_schools(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.SchoolOptionQuery)
    page = queries.list_school_options(current_user(request), query.search, page_of(query), now=timezone.now())
    return respond(
        s.SchoolOptionPage(items=[presenters.school_option(one) for one in page.items], next_cursor=page.next_cursor)
    )


# --- Participants ---------------------------------------------------------------------------------


def _participant(
    request: HttpRequest, participation_id: uuid.UUID, /, *, event_id: uuid.UUID, status: int = 200, **_: object
) -> JsonResponse:
    view = queries.get_participant(current_user(request), event_id, participation_id, now=timezone.now())
    return versioned_response(presenters.participant(view), view.person.version, status)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec(
        "listEventParticipants",
        "The adults who take part in an event.",
        TAG,
        s.ParticipantPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_participants(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = queries.list_participants(current_user(request), event_id, page_of(query), now=timezone.now())
    return respond(
        s.ParticipantPage(items=[presenters.participant(one) for one in page.items], next_cursor=page.next_cursor)
    )


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "addEventParticipant",
        "Add a team member to an event.",
        TAG,
        s.ParticipantResponse,
        status=201,
        request=s.ParticipantCreate,
        errors=(404, 409),
    ),
    recall=_participant,
    limit=WRITES,
)
def add_participant(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ParticipantCreate)
    person = participants.add_participant(
        current_user(request), event_id, body.member_id, body.group, body.rsvp, now=timezone.now()
    )
    return _participant(request, person.pk, event_id=event_id, status=201)


@writes(
    Action.EVENT_VIEW,
    EndpointSpec(
        "updateEventParticipant",
        "Change someone's group or answer, or record whether they came. A retreat records attendance by day.",
        TAG,
        s.ParticipantResponse,
        request=s.ParticipantUpdate,
        errors=(404, 409),
    ),
    recall=_participant,
    versioned=True,
    limit=WRITES,
)
def update_participant(request: HttpRequest, event_id: uuid.UUID, participation_id: uuid.UUID) -> JsonResponse:
    changes = parse_body(request, s.ParticipantUpdate).sent()
    participants.update_participant(
        current_user(request), event_id, participation_id, changes, if_match(request), now=timezone.now()
    )
    return _participant(request, participation_id, event_id=event_id)


# --- Logistics ------------------------------------------------------------------------------------


def _item(
    request: HttpRequest, item_id: uuid.UUID, /, *, event_id: uuid.UUID, status: int = 200, **_: object
) -> JsonResponse:
    view = queries.get_logistics_item(current_user(request), event_id, item_id, now=timezone.now())
    return versioned_response(presenters.logistics(view), view.item.version, status)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec(
        "listEventLogistics",
        "What must be arranged for an event.",
        TAG,
        s.LogisticsPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_logistics(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = queries.list_logistics(current_user(request), event_id, page_of(query), now=timezone.now())
    return respond(
        s.LogisticsPage(items=[presenters.logistics(one) for one in page.items], next_cursor=page.next_cursor)
    )


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "addEventLogistics",
        "Add something that must be arranged.",
        TAG,
        s.LogisticsResponse,
        status=201,
        request=s.LogisticsCreate,
        errors=(404, 409),
    ),
    recall=_item,
    limit=WRITES,
)
def add_logistics(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    new = logistics.NewItem(**dict(parse_body(request, s.LogisticsCreate)))
    item = logistics.add_item(current_user(request), event_id, new, now=timezone.now())
    return _item(request, item.pk, event_id=event_id, status=201)


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "updateEventLogistics",
        "Change an item or how far it is arranged.",
        TAG,
        s.LogisticsResponse,
        request=s.LogisticsUpdate,
        errors=(404, 409),
    ),
    recall=_item,
    versioned=True,
    limit=WRITES,
)
def update_logistics(request: HttpRequest, event_id: uuid.UUID, item_id: uuid.UUID) -> JsonResponse:
    changes = parse_body(request, s.LogisticsUpdate).sent()
    logistics.update_item(current_user(request), event_id, item_id, changes, if_match(request), now=timezone.now())
    return _item(request, item_id, event_id=event_id)

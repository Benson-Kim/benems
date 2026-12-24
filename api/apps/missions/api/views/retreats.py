from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse

from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import in_actor_transaction, reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, respond
from apps.identity.api.schemas import EmptyRequest
from apps.identity.domain.policy import Action
from apps.missions.api import schemas as s
from apps.missions.api.presenters import assignment_response, day_response, session_response
from apps.missions.selectors import retreats as selectors
from apps.missions.services import retreats
from apps.platform.http.etag import if_match


@in_actor_transaction
def _read_day(request: HttpRequest, day_id: uuid.UUID, /, **_: object) -> JsonResponse:
    day = selectors.get_day(current_user(request), day_id)
    return versioned_response(day_response(day), day.version)


@in_actor_transaction
def _read_session(request: HttpRequest, session_id: uuid.UUID, /, **_: object) -> JsonResponse:
    session = selectors.get_session(current_user(request), session_id)
    return versioned_response(session_response(session), session.version)


@in_actor_transaction
def _read_assignment(request: HttpRequest, assignment_id: uuid.UUID, /, **_: object) -> JsonResponse:
    assignment = selectors.get_assignment(current_user(request), assignment_id)
    return versioned_response(assignment_response(assignment), assignment.version)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec(
        "listRetreatDays", "The retreat days of an event.", "retreats", s.RetreatDayListResponse, errors=(404,)
    ),
    sensitive=False,
)
@in_actor_transaction
def list_days(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    days = selectors.list_days(current_user(request), event_id)
    return respond(s.RetreatDayListResponse(items=[day_response(item) for item in days]))


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "createRetreatDay",
        "Add a retreat day to an event and register it as a scope.",
        "retreats",
        s.RetreatDayResponse,
        status=201,
        request=s.RetreatDayCreate,
        errors=(404,),
    ),
    recall=_read_day,
    sensitive=False,
)
def create_day(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.RetreatDayCreate)
    day = retreats.create_day(
        current_user(request), event_id, day_number=body.day_number, local_date=body.local_date, venue=body.venue
    )
    return versioned_response(day_response(day), day.version, status=201)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec("getRetreatDay", "One retreat day.", "retreats", s.RetreatDayResponse, errors=(404,)),
    etag=True,
    sensitive=False,
)
def get_day(request: HttpRequest, day_id: uuid.UUID) -> JsonResponse:
    return _read_day(request, day_id)


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "updateRetreatDay",
        "Change a retreat day. Cancelling it releases its facilitators.",
        "retreats",
        s.RetreatDayResponse,
        request=s.RetreatDayUpdate,
        errors=(404,),
    ),
    recall=_read_day,
    versioned=True,
    sensitive=False,
)
def update_day(request: HttpRequest, day_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.RetreatDayUpdate)
    day = retreats.update_day(current_user(request), day_id, body.sent(), if_match(request))
    return versioned_response(day_response(day), day.version)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec(
        "listRetreatSessions",
        "The sessions of a retreat day, by start time.",
        "retreats",
        s.RetreatSessionListResponse,
        errors=(404,),
    ),
    sensitive=False,
)
@in_actor_transaction
def list_sessions(request: HttpRequest, day_id: uuid.UUID) -> JsonResponse:
    sessions = selectors.list_sessions(current_user(request), day_id)
    return respond(s.RetreatSessionListResponse(items=[session_response(item) for item in sessions]))


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "createRetreatSession",
        "Add a session to a retreat day and register it as a scope.",
        "retreats",
        s.RetreatSessionResponse,
        status=201,
        request=s.RetreatSessionCreate,
        errors=(404,),
    ),
    recall=_read_session,
    sensitive=False,
)
def create_session(request: HttpRequest, day_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.RetreatSessionCreate)
    draft = retreats.SessionDraft(
        title=body.title, objective=body.objective, starts_at=body.starts_at, ends_at=body.ends_at
    )
    session = retreats.create_session(current_user(request), day_id, draft)
    return versioned_response(session_response(session), session.version, status=201)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec("getRetreatSession", "One retreat session.", "retreats", s.RetreatSessionResponse, errors=(404,)),
    etag=True,
    sensitive=False,
)
def get_session(request: HttpRequest, session_id: uuid.UUID) -> JsonResponse:
    return _read_session(request, session_id)


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "updateRetreatSession",
        "Change a session. A new time is refused with RESOURCE_CONFLICT when a facilitator is not available then.",
        "retreats",
        s.RetreatSessionResponse,
        request=s.RetreatSessionUpdate,
        errors=(404,),
    ),
    recall=_read_session,
    versioned=True,
    sensitive=False,
)
def update_session(request: HttpRequest, session_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.RetreatSessionUpdate)
    session = retreats.update_session(current_user(request), session_id, body.sent(), if_match(request))
    return versioned_response(session_response(session), session.version)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec(
        "listFacilitators",
        "Who facilitates a session.",
        "retreats",
        s.FacilitatorAssignmentListResponse,
        errors=(404,),
    ),
    sensitive=False,
)
@in_actor_transaction
def list_facilitators(request: HttpRequest, session_id: uuid.UUID) -> JsonResponse:
    items = selectors.list_facilitators(current_user(request), session_id)
    return respond(s.FacilitatorAssignmentListResponse(items=[assignment_response(item) for item in items]))


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "assignFacilitator",
        "Assign a facilitator. Refused with RESOURCE_CONFLICT when they are not available at that time.",
        "retreats",
        s.FacilitatorAssignmentResponse,
        status=201,
        request=s.FacilitatorAssign,
        errors=(404,),
    ),
    recall=_read_assignment,
    sensitive=False,
)
def assign_facilitator(request: HttpRequest, session_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.FacilitatorAssign)
    assignment = retreats.assign_facilitator(current_user(request), session_id, body.facilitator_id)
    return versioned_response(assignment_response(assignment), assignment.version, status=201)


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "releaseFacilitator",
        "Release a facilitator from a session.",
        "retreats",
        s.FacilitatorAssignmentResponse,
        request=EmptyRequest,
        errors=(404,),
    ),
    recall=_read_assignment,
    versioned=True,
    sensitive=False,
)
def release_facilitator(request: HttpRequest, assignment_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    assignment = retreats.release_facilitator(current_user(request), assignment_id, if_match(request))
    return versioned_response(assignment_response(assignment), assignment.version)

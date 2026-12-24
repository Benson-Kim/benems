from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse

from apps.identity.api.decorators import current_user
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery
from apps.identity.domain.policy import Action
from apps.missions.api import schemas as s
from apps.missions.api.drafts import event_draft
from apps.missions.api.presenters import mission_response
from apps.missions.domain.programme import EventType
from apps.missions.selectors import events as selectors
from apps.missions.services import events
from apps.platform.api.compose import reads, respond_versioned, writes
from apps.platform.http.etag import if_match


@reads(
    EndpointSpec(
        "listMissions", "Mission trips you can see, newest first.", "missions", s.MissionListResponse, query=CursorQuery
    ),
    Action.EVENT_VIEW,
)
def list_missions(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = selectors.list_missions(current_user(request), cursor=query.cursor, limit=query.limit)
    return respond(
        s.MissionListResponse(items=[mission_response(item) for item in page.items], next_cursor=page.next_cursor)
    )


@writes(
    EndpointSpec(
        "createMission",
        "Create a mission trip with its event.",
        "missions",
        s.MissionResponse,
        status=201,
        request=s.MissionCreate,
    ),
    Action.EVENT_EDIT,
    find=selectors.get_mission,
)
def create_mission(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.MissionCreate)
    trip = events.TripDraft(
        occurrence_code=body.occurrence_code,
        cycle_label=body.cycle_label,
        planned_arrival=body.planned_arrival,
        planned_departure=body.planned_departure,
        us_liaison_id=body.us_liaison_id,
        kenya_coordinator_id=body.kenya_coordinator_id,
    )
    mission = events.create_mission(current_user(request), event_draft(body, EventType.MISSION_TRIP), trip)
    return respond_versioned(mission_response(mission), mission.version, status=201)


@reads(
    EndpointSpec("getMission", "One mission trip.", "missions", s.MissionResponse, errors=(404,)),
    Action.EVENT_VIEW,
    etag=True,
)
def get_mission(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    mission = selectors.get_mission(current_user(request), event_id)
    return respond_versioned(mission_response(mission), mission.version)


@writes(
    EndpointSpec(
        "updateMission",
        "Change a trip's own details. New dates start a new programme revision.",
        "missions",
        s.MissionResponse,
        request=s.MissionUpdate,
        errors=(404,),
    ),
    Action.EVENT_EDIT,
    find=selectors.get_mission,
    if_match=True,
)
def update_mission(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.MissionUpdate)
    mission = events.update_mission(current_user(request), event_id, body.changes(), if_match(request))
    return respond_versioned(mission_response(mission), mission.version)

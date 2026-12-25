from __future__ import annotations

import uuid

from django.http import HttpRequest, HttpResponse, HttpResponseBase, JsonResponse
from django.utils import timezone
from django.utils.http import content_disposition_header

from apps.exports.domain.cells import csv_cell
from apps.filestore.responses import FILE_POLICY
from apps.identity.api.decorators import (
    current_user,
    rate_limited,
    require_authenticated,
    require_policy,
    require_step_up_mfa,
)
from apps.identity.api.endpoints import reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery, EmptyRequest
from apps.identity.domain.policy import Action
from apps.missions.api import presenters
from apps.missions.api.common import DECISIONS, DOWNLOADS_PER_HOUR, HOUR, PACKS, TAG, WRITES, page_of
from apps.missions.api.schemas import missions as s
from apps.missions.api.schemas import retreats as rs
from apps.missions.api.schemas.events import EventResponse
from apps.missions.domain.enums import EventType
from apps.missions.domain.pack import to_csv
from apps.missions.selectors import queries
from apps.missions.services import approvals, events, missions, packs, retreats, visits
from apps.platform.http.etag import if_match


def _mission(request: HttpRequest, mission_id: uuid.UUID, /, *, status: int = 200, **_: object) -> JsonResponse:
    view = queries.get_mission(current_user(request), mission_id, now=timezone.now())
    return versioned_response(presenters.mission(view), view.trip.base.event.version, status)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec("listMissionTrips", "Mission trips, newest first.", TAG, s.MissionPage, query=s.MissionQuery),
)
def list_missions(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.MissionQuery)
    filters = queries.EventFilters(phase=query.phase, search=query.search, archived=query.archived)
    page = queries.list_missions(current_user(request), filters, page_of(query), now=timezone.now())
    return respond(
        s.MissionPage(items=[presenters.mission_summary(one) for one in page.items], next_cursor=page.next_cursor)
    )


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "createMissionTrip",
        "Create a mission trip, one for each year.",
        TAG,
        s.MissionResponse,
        status=201,
        request=s.MissionCreate,
        errors=(404, 409),
    ),
    recall=_mission,
    limit=WRITES,
)
def create_mission(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.MissionCreate)
    new = missions.NewMission(
        event=events.NewEvent(
            type=EventType.MISSION_TRIP,
            title=body.title,
            edition=body.edition,
            owner_id=body.owner_id,
            starts_on=body.starts_on,
            ends_on=body.ends_on,
            venue=body.venue,
        ),
        occurrence_code=body.occurrence_code,
        cycle_label=body.cycle_label,
        cycle_year=body.cycle_year,
        us_liaison_id=body.us_liaison_id,
        kenya_coordinator_id=body.kenya_coordinator_id,
    )
    return _mission(request, missions.create_mission(current_user(request), new, now=timezone.now()).pk, status=201)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec("getMissionTrip", "One mission trip and how far its plan is.", TAG, s.MissionResponse, errors=(404,)),
    etag=True,
)
def get_mission(request: HttpRequest, mission_id: uuid.UUID) -> JsonResponse:
    return _mission(request, mission_id)


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "updateMissionTrip",
        "Change a mission trip's details.",
        TAG,
        s.MissionResponse,
        request=s.MissionUpdate,
        errors=(404, 409),
    ),
    recall=_mission,
    versioned=True,
    limit=WRITES,
)
def update_mission(request: HttpRequest, mission_id: uuid.UUID) -> JsonResponse:
    changes = parse_body(request, s.MissionUpdate).sent()
    missions.update_mission(current_user(request), mission_id, changes, if_match(request), now=timezone.now())
    return _mission(request, mission_id)


def _move(move: s.EventMove | s.RetreatDayMove | s.RetreatSessionMove) -> missions.Move:
    named = move.model_dump(include=move.model_fields_set - {"kind", "id", "version"})
    return missions.Move(kind=move.kind, subject_id=move.id, version=move.version, values=named)


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "rescheduleMissionTrip",
        "Move the whole programme by some days, or the named parts to new dates and times. All of it or none of it.",
        TAG,
        s.MissionResponse,
        request=s.MissionReschedule,
        errors=(404, 409),
    ),
    recall=_mission,
    versioned=True,
    limit=WRITES,
)
def reschedule_mission(request: HttpRequest, mission_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.MissionReschedule)
    missions.reschedule_mission(
        current_user(request),
        mission_id,
        if_match(request),
        shift_days=body.shift_days,
        moves=[_move(one) for one in body.changes],
        now=timezone.now(),
    )
    return _mission(request, mission_id)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec(
        "listMissionScheduleChanges",
        "What moved in the programme, newest first.",
        TAG,
        s.ScheduleChangePage,
        query=CursorQuery,
        errors=(404,),
    ),
    sensitive=False,
)
def list_schedule_changes(request: HttpRequest, mission_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = queries.list_schedule_changes(current_user(request), mission_id, page_of(query), now=timezone.now())
    return respond(
        s.ScheduleChangePage(
            items=[presenters.schedule_change(one) for one in page.items], next_cursor=page.next_cursor
        )
    )


# --- Approvals ------------------------------------------------------------------------------------


def _approval(
    request: HttpRequest, approval_id: uuid.UUID, /, *, mission_id: uuid.UUID, status: int = 200, **_: object
) -> JsonResponse:
    decision = queries.get_approval(current_user(request), mission_id, approval_id, now=timezone.now())
    return respond(presenters.approval(decision), status)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec(
        "listMissionApprovals",
        "Every decision about the plan, newest first.",
        TAG,
        s.ApprovalPage,
        query=CursorQuery,
        errors=(404,),
    ),
    sensitive=False,
)
def list_approvals(request: HttpRequest, mission_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = queries.list_approvals(current_user(request), mission_id, page_of(query), now=timezone.now())
    return respond(s.ApprovalPage(items=[presenters.approval(one) for one in page.items], next_cursor=page.next_cursor))


@writes(
    Action.EVENT_VIEW,
    EndpointSpec(
        "decideMissionPlan",
        "Approve or reject the plan as it stands, or withdraw an approval. A changed plan needs a new decision.",
        TAG,
        s.ApprovalResponse,
        status=201,
        request=s.PlanDecision,
        errors=(404, 409),
    ),
    recall=_approval,
    versioned=True,
    step_up=True,
    limit=DECISIONS,
)
def decide_plan(request: HttpRequest, mission_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.PlanDecision)
    decision = approvals.decide_plan(
        current_user(request), mission_id, body.category, body.outcome, if_match(request), now=timezone.now()
    )
    return _approval(request, decision.pk, mission_id=mission_id, status=201)


# --- School visits --------------------------------------------------------------------------------


def _visit(request: HttpRequest, visit_id: uuid.UUID, /, *, status: int = 200, **_: object) -> JsonResponse:
    view = queries.get_visit(current_user(request), visit_id, now=timezone.now())
    return versioned_response(presenters.visit(view), view.base.event.version, status)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec(
        "listMissionSchoolVisits",
        "The school visits of a mission trip that the caller may see.",
        TAG,
        s.VisitPage,
        query=s.VisitQuery,
        errors=(404,),
    ),
)
def list_visits(request: HttpRequest, mission_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, s.VisitQuery)
    page = queries.list_visits(
        current_user(request), mission_id, page_of(query), archived=query.archived, now=timezone.now()
    )
    return respond(s.VisitPage(items=[presenters.visit(one) for one in page.items], next_cursor=page.next_cursor))


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "createSchoolVisit",
        "Add a school visit to a mission trip.",
        TAG,
        s.VisitResponse,
        status=201,
        request=s.VisitCreate,
        errors=(404, 409),
    ),
    recall=_visit,
    versioned=True,
    limit=WRITES,
)
def create_visit(request: HttpRequest, mission_id: uuid.UUID) -> JsonResponse:
    new = visits.NewVisit(**dict(parse_body(request, s.VisitCreate)))
    visit = visits.create_visit(current_user(request), mission_id, new, if_match(request), now=timezone.now())
    return _visit(request, visit.pk, status=201)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec("getSchoolVisit", "One school visit.", TAG, s.VisitResponse, errors=(404,)),
    etag=True,
)
def get_visit(request: HttpRequest, visit_id: uuid.UUID) -> JsonResponse:
    return _visit(request, visit_id)


@writes(
    Action.EVENT_VIEW,
    EndpointSpec(
        "updateSchoolVisit",
        "Change a school visit. Planned numbers and the numbers who came need different authority.",
        TAG,
        s.VisitResponse,
        request=s.VisitUpdate,
        errors=(404, 409),
    ),
    recall=_visit,
    versioned=True,
    limit=WRITES,
)
def update_visit(request: HttpRequest, visit_id: uuid.UUID) -> JsonResponse:
    changes = parse_body(request, s.VisitUpdate).sent()
    visits.update_visit(current_user(request), visit_id, changes, if_match(request), now=timezone.now())
    return _visit(request, visit_id)


# --- Retreat --------------------------------------------------------------------------------------


def _days(request: HttpRequest, retreat_id: uuid.UUID, status: int = 200) -> JsonResponse:
    days = queries.list_days(current_user(request), retreat_id, now=timezone.now())
    return respond(rs.RetreatDayList(items=[presenters.day(one) for one in days]), status)


def _retreat(request: HttpRequest, retreat_id: uuid.UUID, /, *, status: int = 200, **_: object) -> JsonResponse:
    view = queries.get_event(current_user(request), retreat_id, now=timezone.now())
    return versioned_response(presenters.event(view), view.event.version, status)


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "createRetreat",
        "Create the retreat of a mission trip with its three days, one after another.",
        TAG,
        EventResponse,
        status=201,
        request=rs.RetreatCreate,
        errors=(404, 409),
    ),
    recall=_retreat,
    versioned=True,
    limit=WRITES,
)
def create_retreat(request: HttpRequest, mission_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, rs.RetreatCreate)
    retreat = retreats.create_retreat(
        current_user(request), mission_id, if_match(request), **dict(body), now=timezone.now()
    )
    return _retreat(request, retreat.pk, status=201)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec(
        "listRetreatDays", "The days of a retreat that the caller may see.", TAG, rs.RetreatDayList, errors=(404,)
    ),
)
def list_days(request: HttpRequest, retreat_id: uuid.UUID) -> JsonResponse:
    return _days(request, retreat_id)


# --- Operations packs -----------------------------------------------------------------------------


def _pack(
    request: HttpRequest, ticket_id: uuid.UUID, /, *, mission_id: uuid.UUID, status: int = 200, **_: object
) -> JsonResponse:
    view = queries.get_own_pack(current_user(request), mission_id, ticket_id, now=timezone.now())
    return respond(presenters.pack(view), status)


@reads(
    Action.MISSION_EXPORT_PACK,
    EndpointSpec(
        "listOperationsPacks",
        "The caller's own operations packs of a mission trip.",
        TAG,
        s.PackPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_packs(request: HttpRequest, mission_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = queries.list_own_packs(current_user(request), mission_id, page_of(query), now=timezone.now())
    return respond(s.PackPage(items=[presenters.pack(one) for one in page.items], next_cursor=page.next_cursor))


@writes(
    Action.MISSION_EXPORT_PACK,
    EndpointSpec(
        "prepareOperationsPack",
        "Prepare a copy of the plan to take along. Only its requester can download it, for 24 hours at most.",
        TAG,
        s.PackResponse,
        status=201,
        request=s.PackCreate,
        errors=(404, 409),
    ),
    recall=_pack,
    step_up=True,
    limit=PACKS,
)
def prepare_pack(request: HttpRequest, mission_id: uuid.UUID) -> JsonResponse:
    purpose = parse_body(request, s.PackCreate).purpose
    pack = packs.prepare_pack(current_user(request), mission_id, purpose, now=timezone.now())
    return _pack(request, pack.pk, mission_id=mission_id, status=201)


@writes(
    Action.MISSION_EXPORT_PACK,
    EndpointSpec(
        "withdrawOperationsPack",
        "Withdraw one of the caller's own packs and remove what it held.",
        TAG,
        s.PackResponse,
        request=EmptyRequest,
        errors=(404,),
    ),
    recall=_pack,
    limit=WRITES,
)
def withdraw_pack(request: HttpRequest, mission_id: uuid.UUID, ticket_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    packs.withdraw_pack(current_user(request), mission_id, ticket_id, now=timezone.now())
    return _pack(request, ticket_id, mission_id=mission_id)


def _requester(request: HttpRequest) -> str:
    return str(current_user(request).pk)


@endpoint(
    EndpointSpec(
        "downloadOperationsPack",
        "Download one of the caller's own packs while it is open. Each download is recorded.",
        TAG,
        None,
        response_media=("text/csv",),
        errors=(404, 409),
    )
)
@require_authenticated
@require_policy(Action.MISSION_EXPORT_PACK)
@require_step_up_mfa()
@rate_limited("missions-pack-download", DOWNLOADS_PER_HOUR, HOUR, _requester)
def download_pack(request: HttpRequest, mission_id: uuid.UUID, ticket_id: uuid.UUID) -> HttpResponseBase:
    code, rows = packs.open_pack(current_user(request), mission_id, ticket_id, now=timezone.now())
    response = HttpResponse(to_csv(rows, csv_cell), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = (
        content_disposition_header(as_attachment=True, filename=f"{code}-operations-pack.csv") or "attachment"
    )
    response["Content-Security-Policy"] = FILE_POLICY
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response

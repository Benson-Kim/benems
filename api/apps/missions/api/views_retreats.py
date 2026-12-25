from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery, EmptyRequest
from apps.identity.domain.policy import Action
from apps.missions.api import presenters
from apps.missions.api.common import TAG, WRITES, page_of
from apps.missions.api.schemas import retreats as s
from apps.missions.selectors import queries
from apps.missions.services import retreats, volunteers
from apps.platform.http.etag import if_match


def _day(request: HttpRequest, day_id: uuid.UUID, /, **_: object) -> JsonResponse:
    view = queries.get_day(current_user(request), day_id, now=timezone.now())
    return versioned_response(presenters.day(view), view.day.version)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec("getRetreatDay", "One day of a retreat.", TAG, s.RetreatDayResponse, errors=(404,)),
    etag=True,
)
def get_day(request: HttpRequest, day_id: uuid.UUID) -> JsonResponse:
    return _day(request, day_id)


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "updateRetreatDay",
        "Change the venue or the state of a day. Its date moves with the programme.",
        TAG,
        s.RetreatDayResponse,
        request=s.RetreatDayUpdate,
        errors=(404, 409),
    ),
    recall=_day,
    versioned=True,
    limit=WRITES,
)
def update_day(request: HttpRequest, day_id: uuid.UUID) -> JsonResponse:
    changes = parse_body(request, s.RetreatDayUpdate).sent()
    retreats.update_day(current_user(request), day_id, if_match(request), **changes, now=timezone.now())
    return _day(request, day_id)


# --- Sessions -------------------------------------------------------------------------------------


def _session(request: HttpRequest, session_id: uuid.UUID, /, *, status: int = 200, **_: object) -> JsonResponse:
    view = queries.get_session(current_user(request), session_id, now=timezone.now())
    return versioned_response(presenters.session(view), view.session.version, status)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec("listRetreatSessions", "The sessions of a day, in order.", TAG, s.RetreatSessionList, errors=(404,)),
)
def list_sessions(request: HttpRequest, day_id: uuid.UUID) -> JsonResponse:
    found = queries.list_sessions(current_user(request), day_id, now=timezone.now())
    return respond(s.RetreatSessionList(items=[presenters.session(one) for one in found]))


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "createRetreatSession",
        "Add a session to a day.",
        TAG,
        s.RetreatSessionResponse,
        status=201,
        request=s.RetreatSessionCreate,
        errors=(404, 409),
    ),
    recall=_session,
    limit=WRITES,
)
def create_session(request: HttpRequest, day_id: uuid.UUID) -> JsonResponse:
    new = retreats.NewSession(**dict(parse_body(request, s.RetreatSessionCreate)))
    session = retreats.create_session(current_user(request), day_id, new, now=timezone.now())
    return _session(request, session.pk, status=201)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec("getRetreatSession", "One session.", TAG, s.RetreatSessionResponse, errors=(404,)),
    etag=True,
)
def get_session(request: HttpRequest, session_id: uuid.UUID) -> JsonResponse:
    return _session(request, session_id)


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "updateRetreatSession",
        "Change or cancel a session. Its volunteers move with its times.",
        TAG,
        s.RetreatSessionResponse,
        request=s.RetreatSessionUpdate,
        errors=(404, 409),
    ),
    recall=_session,
    versioned=True,
    limit=WRITES,
)
def update_session(request: HttpRequest, session_id: uuid.UUID) -> JsonResponse:
    changes = parse_body(request, s.RetreatSessionUpdate).sent()
    retreats.update_session(current_user(request), session_id, changes, if_match(request), now=timezone.now())
    return _session(request, session_id)


# --- Attendance and counts ------------------------------------------------------------------------


def _attendance(
    request: HttpRequest, page: queries.PageAsk | uuid.UUID | None, /, *, day_id: uuid.UUID, **_: object
) -> JsonResponse:
    """A retry passes no page, and gets the first one as the recording itself does."""
    asked = page if isinstance(page, queries.PageAsk) else queries.PageAsk(limit=100)
    found = queries.list_day_attendance(current_user(request), day_id, asked, now=timezone.now())
    return respond(
        s.AttendancePage(items=[presenters.attendance(one) for one in found.items], next_cursor=found.next_cursor)
    )


@reads(
    Action.EVENT_VIEW,
    EndpointSpec(
        "listRetreatDayAttendance",
        "Everyone who takes part in the retreat, and whether they came on this day.",
        TAG,
        s.AttendancePage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_attendance(request: HttpRequest, day_id: uuid.UUID) -> JsonResponse:
    return _attendance(request, page_of(parse_query(request, CursorQuery)), day_id=day_id)


@writes(
    Action.MISSION_RECORD_ATTENDANCE,
    EndpointSpec(
        "recordRetreatDayAttendance",
        "Record who came on this day. An entry someone else changed meanwhile refuses the whole request.",
        TAG,
        s.AttendancePage,
        request=s.AttendanceRecord,
        errors=(404, 409, 412),
    ),
    recall=_attendance,
    limit=WRITES,
)
def record_attendance(request: HttpRequest, day_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.AttendanceRecord)
    entries = [retreats.AttendanceEntry(**dict(one)) for one in body.entries]
    retreats.record_day_attendance(current_user(request), day_id, entries, now=timezone.now())
    return _attendance(request, None, day_id=day_id)


def _count(
    request: HttpRequest, count_id: uuid.UUID, /, *, day_id: uuid.UUID, status: int = 200, **_: object
) -> JsonResponse:
    view = queries.get_school_count(current_user(request), day_id, count_id, now=timezone.now())
    return versioned_response(presenters.school_count(view), view.count.version, status)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec(
        "listSchoolCounts",
        "How many pupils of each school are expected and came on this day. None of them is named.",
        TAG,
        s.SchoolCountPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_counts(request: HttpRequest, day_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = queries.list_school_counts(current_user(request), day_id, page_of(query), now=timezone.now())
    return respond(
        s.SchoolCountPage(items=[presenters.school_count(one) for one in page.items], next_cursor=page.next_cursor)
    )


@writes(
    Action.MISSION_EDIT_PLANNED_COUNT,
    EndpointSpec(
        "addSchoolCount",
        "Expect pupils of a school on this day.",
        TAG,
        s.SchoolCountResponse,
        status=201,
        request=s.SchoolCountCreate,
        errors=(404, 409),
    ),
    recall=_count,
    limit=WRITES,
)
def add_count(request: HttpRequest, day_id: uuid.UUID) -> JsonResponse:
    new = retreats.NewSchoolCount(**dict(parse_body(request, s.SchoolCountCreate)))
    count = retreats.add_school_count(current_user(request), day_id, new, now=timezone.now())
    return _count(request, count.pk, day_id=day_id, status=201)


@writes(
    Action.EVENT_VIEW,
    EndpointSpec(
        "updateSchoolCount",
        "Change how many pupils are planned, or record how many came. The two need different authority.",
        TAG,
        s.SchoolCountResponse,
        request=s.SchoolCountUpdate,
        errors=(404, 409),
    ),
    recall=_count,
    versioned=True,
    limit=WRITES,
)
def update_count(request: HttpRequest, day_id: uuid.UUID, count_id: uuid.UUID) -> JsonResponse:
    changes = parse_body(request, s.SchoolCountUpdate).sent()
    retreats.update_school_count(
        current_user(request), day_id, count_id, changes, if_match(request), now=timezone.now()
    )
    return _count(request, count_id, day_id=day_id)


# --- Volunteers -----------------------------------------------------------------------------------


def _assignment(request: HttpRequest, assignment_id: uuid.UUID, /, *, status: int = 200, **_: object) -> JsonResponse:
    view = queries.get_assignment(current_user(request), assignment_id, now=timezone.now())
    return versioned_response(presenters.assignment(view), view.assignment.version, status)


@reads(
    Action.EVENT_VIEW,
    EndpointSpec(
        "listVolunteerAssignments",
        "The volunteers of an event, in the order of their time.",
        TAG,
        s.AssignmentPage,
        query=s.AssignmentQuery,
        errors=(404,),
    ),
)
def list_assignments(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, s.AssignmentQuery)
    filters = queries.AssignmentFilters(day_id=query.day_id, session_id=query.session_id, status=query.status)
    page = queries.list_assignments(current_user(request), event_id, filters, page_of(query), now=timezone.now())
    return respond(
        s.AssignmentPage(items=[presenters.assignment(one) for one in page.items], next_cursor=page.next_cursor)
    )


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "proposeVolunteer",
        "Propose a volunteer for an event, a day or a session.",
        TAG,
        s.AssignmentResponse,
        status=201,
        request=s.AssignmentCreate,
        errors=(404, 409),
    ),
    recall=_assignment,
    limit=WRITES,
)
def propose_volunteer(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    new = volunteers.NewAssignment(**dict(parse_body(request, s.AssignmentCreate)))
    assignment = volunteers.propose_volunteer(current_user(request), event_id, new, now=timezone.now())
    return _assignment(request, assignment.pk, status=201)


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "confirmVolunteer",
        "Confirm a proposed volunteer. A volunteer who is not free is refused, without saying why.",
        TAG,
        s.AssignmentResponse,
        request=EmptyRequest,
        errors=(404, 409),
    ),
    recall=_assignment,
    versioned=True,
    limit=WRITES,
)
def confirm_volunteer(request: HttpRequest, assignment_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    volunteers.confirm_volunteer(current_user(request), assignment_id, if_match(request), now=timezone.now())
    return _assignment(request, assignment_id)


@writes(
    Action.EVENT_EDIT,
    EndpointSpec(
        "releaseVolunteer",
        "Release a volunteer. A released assignment stays on record and cannot be confirmed again.",
        TAG,
        s.AssignmentResponse,
        request=EmptyRequest,
        errors=(404, 409),
    ),
    recall=_assignment,
    versioned=True,
    limit=WRITES,
)
def release_volunteer(request: HttpRequest, assignment_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    volunteers.release_volunteer(current_user(request), assignment_id, if_match(request), now=timezone.now())
    return _assignment(request, assignment_id)

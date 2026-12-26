from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import (
    current_user,
    idempotent_endpoint,
    rate_limited,
    require_authenticated,
    require_policy,
)
from apps.identity.api.endpoints import reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match
from apps.workspaces.api import schemas as s
from apps.workspaces.domain.sharing import WindowState
from apps.workspaces.models import SchoolActivityWindow
from apps.workspaces.services import coordination

TAG = "coordination"


def window_response(row: SchoolActivityWindow) -> s.WindowResponse:
    return s.WindowResponse(
        id=row.id,
        version=row.version,
        workspace_id=row.workspace_id,
        school_id=row.school_id,
        title=row.title,
        note=row.note,
        starts_at=row.starts_at,
        ends_at=row.ends_at,
        state=WindowState(row.state),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _respond(row: SchoolActivityWindow, status: int = 200) -> JsonResponse:
    return versioned_response(window_response(row), row.version, status)


def _read(request: HttpRequest, window_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return _respond(coordination.get_window(current_user(request), window_id, now=timezone.now()))


@reads(
    Action.COORDINATION_VIEW,
    EndpointSpec(
        "listCoordinationSchools",
        "Schools whose shared calendar you may open, by name.",
        TAG,
        s.SchoolChoiceList,
        query=s.SchoolChoiceQuery,
    ),
    sensitive=False,
)
def list_schools(request: HttpRequest) -> JsonResponse:
    search = parse_query(request, s.SchoolChoiceQuery).search
    choices = coordination.find_schools(current_user(request), search, now=timezone.now())
    return respond(
        s.SchoolChoiceList(
            items=[s.SchoolChoice(id=key, name=name) for key, name in choices.found], has_more=choices.has_more
        )
    )


@reads(
    Action.COORDINATION_VIEW,
    EndpointSpec(
        "listSchoolWindows",
        "When a school is busy. Visits of other committees are only times.",
        TAG,
        s.SchoolCalendarResponse,
        query=s.WindowQuery,
    ),
)
def list_windows(request: HttpRequest, school_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, s.WindowQuery)
    calendar = coordination.school_calendar(
        current_user(request), school_id, starts_at=query.starts_at, ends_at=query.ends_at, now=timezone.now()
    )
    return respond(
        s.SchoolCalendarResponse(
            items=[window_response(row) for row in calendar.own],
            busy=[s.BusySlotResponse(starts_at=slot.starts_at, ends_at=slot.ends_at) for slot in calendar.busy],
        )
    )


@writes(
    Action.COORDINATION_PLAN,
    EndpointSpec(
        "planSchoolWindow",
        "Put a visit of your committee on the shared calendar of a school.",
        TAG,
        s.WindowResponse,
        status=201,
        request=s.WindowCreate,
        errors=(404, 409),
    ),
    recall=_read,
)
def plan_window(request: HttpRequest, school_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.WindowCreate)
    row = coordination.plan_window(
        current_user(request),
        body.workspace_id,
        school_id,
        title=body.title,
        note=body.note,
        starts_at=body.starts_at,
        ends_at=body.ends_at,
        now=timezone.now(),
    )
    return _respond(row, 201)


@reads(
    Action.COORDINATION_PLAN,
    EndpointSpec("getSchoolWindow", "One visit you may open.", TAG, s.WindowResponse, errors=(404,)),
    etag=True,
)
def get_window(request: HttpRequest, window_id: uuid.UUID) -> JsonResponse:
    return _read(request, window_id)


@writes(
    Action.COORDINATION_PLAN,
    EndpointSpec(
        "updateSchoolWindow",
        "Move, confirm or cancel a visit.",
        TAG,
        s.WindowResponse,
        request=s.WindowUpdate,
        errors=(404, 409),
    ),
    recall=_read,
    versioned=True,
)
def update_window(request: HttpRequest, window_id: uuid.UUID) -> JsonResponse:
    changes = parse_body(request, s.WindowUpdate).sent()
    return _respond(
        coordination.change_window(
            current_user(request), window_id, changes, expected=if_match(request), now=timezone.now()
        )
    )


@endpoint(
    EndpointSpec(
        "recordBeneficiaryContacts",
        "Record that your committee contacted these beneficiaries on a day.",
        TAG,
        s.ContactsResponse,
        status=201,
        request=s.ContactsCreate,
        errors=(404, 409),
    )
)
@require_authenticated
@require_policy(Action.COORDINATION_PLAN)
@idempotent_endpoint
def record_contacts(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.ContactsCreate)
    recorded = coordination.record_contacts(
        current_user(request),
        body.workspace_id,
        body.beneficiary_ids,
        channel=body.channel,
        contact_on=body.contact_on,
        now=timezone.now(),
    )
    return respond(s.ContactsResponse(recorded=recorded), status=201)


def _person(request: HttpRequest) -> str:
    return str(current_user(request).pk)


@endpoint(
    EndpointSpec(
        "checkBeneficiaryLoad",
        "How many of a group were contacted lately by any committee. Never who, or by whom.",
        TAG,
        s.ContactCheckResponse,
        request=s.ContactCheckRequest,
    )
)
@require_authenticated
@require_policy(Action.COORDINATION_PLAN)
# Asking about one person at a time would undo the counting, so there is a limit on questions.
@rate_limited("workspaces.contact-check", 60, 3600, _person)
def check_load(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.ContactCheckRequest)
    found = coordination.check_contacts(
        current_user(request), body.beneficiary_ids, body.proposed_date, now=timezone.now()
    )
    return respond(
        s.ContactCheckResponse(
            total_checked=found.total_checked,
            in_cooldown_count=found.in_cooldown_count,
            next_clear_date=found.next_clear_date,
        )
    )

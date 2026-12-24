from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import (
    current_user,
    idempotent_endpoint,
    require_authenticated,
    require_policy,
    require_step_up_mfa,
)
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match, require_if_match, sends_etag, with_etag
from apps.scholarships.api.common import TAG, cycle_replay, staff_writes
from apps.scholarships.api.schemas import cycles as s
from apps.scholarships.services import cycles, queries


@endpoint(
    EndpointSpec(
        "listScholarshipCycles",
        "Scholarship cycles, newest first.",
        TAG,
        s.ScholarshipCycleListResponse,
        query=s.ScholarshipCycleQuery,
    )
)
@require_authenticated
@require_policy(Action.SCHOLARSHIP_VIEW)
def list_cycles(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.ScholarshipCycleQuery)
    page = queries.list_cycles(
        current_user(request),
        queries.CycleFilters(state=query.state),
        cursor=query.cursor,
        limit=query.limit,
        now=timezone.now(),
    )
    return respond(
        s.ScholarshipCycleListResponse(
            items=[s.ScholarshipCycleResponse.model_validate(item) for item in page.items],
            next_cursor=page.next_cursor,
        )
    )


@endpoint(
    EndpointSpec(
        "createScholarshipCycle",
        "Set up a cycle as a draft.",
        TAG,
        s.ScholarshipCycleReceipt,
        status=201,
        request=s.ScholarshipCycleCreate,
        errors=(429,),
    )
)
@require_authenticated
@staff_writes
@require_policy(Action.SCHOLARSHIP_MANAGE)
@sends_etag
@idempotent_endpoint(replay_guard=cycle_replay)
def create_cycle(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.ScholarshipCycleCreate)
    cycle = cycles.create_cycle(
        current_user(request),
        label=body.label,
        opens_on=body.opens_on,
        closes_on=body.closes_on,
        min_required_reviews=body.min_required_reviews,
        required_checklist_keys=body.required_checklist_keys,
        now=timezone.now(),
    )
    return with_etag(respond(s.ScholarshipCycleReceipt.model_validate(cycle), status=201), cycle.version)


@endpoint(EndpointSpec("getScholarshipCycle", "One scholarship cycle.", TAG, s.ScholarshipCycleResponse, errors=(404,)))
@require_authenticated
@require_policy(Action.SCHOLARSHIP_VIEW)
@sends_etag
def get_cycle(request: HttpRequest, cycle_id: uuid.UUID) -> JsonResponse:
    cycle = queries.get_cycle(current_user(request), cycle_id, now=timezone.now())
    return with_etag(respond(s.ScholarshipCycleResponse.model_validate(cycle)), cycle.version)


@endpoint(
    EndpointSpec(
        "updateScholarshipCycle",
        "Change a cycle's name or dates and, before it opens, its review rules.",
        TAG,
        s.ScholarshipCycleReceipt,
        request=s.ScholarshipCyclePatch,
        errors=(404, 429),
    )
)
@require_authenticated
@staff_writes
@require_policy(Action.SCHOLARSHIP_MANAGE)
@require_if_match
@idempotent_endpoint(replay_guard=cycle_replay)
def update_cycle(request: HttpRequest, cycle_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipCyclePatch)
    cycle = cycles.update_cycle(
        current_user(request), cycle_id, body.changes(), expected=if_match(request), now=timezone.now()
    )
    return with_etag(respond(s.ScholarshipCycleReceipt.model_validate(cycle)), cycle.version)


@endpoint(
    EndpointSpec(
        "changeScholarshipCycleState",
        "Open a cycle for applications, or close it.",
        TAG,
        s.ScholarshipCycleReceipt,
        request=s.ScholarshipCycleStateChange,
        errors=(404, 429),
    )
)
@require_authenticated
@staff_writes
@require_policy(Action.SCHOLARSHIP_MANAGE)
@require_step_up_mfa()
@require_if_match
@idempotent_endpoint(replay_guard=cycle_replay)
def change_cycle_state(request: HttpRequest, cycle_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipCycleStateChange)
    cycle = cycles.transition_cycle(
        current_user(request), cycle_id, body.action, expected=if_match(request), now=timezone.now()
    )
    return with_etag(respond(s.ScholarshipCycleReceipt.model_validate(cycle)), cycle.version)


@endpoint(
    EndpointSpec(
        "getScholarshipSummary",
        "Counts over the applications and awards the caller may see.",
        TAG,
        s.ScholarshipSummaryResponse,
    )
)
@require_authenticated
@require_policy(Action.SCHOLARSHIP_VIEW)
def get_summary(request: HttpRequest) -> JsonResponse:
    summary = queries.summary(current_user(request), now=timezone.now())
    return respond(s.ScholarshipSummaryResponse.model_validate(summary))

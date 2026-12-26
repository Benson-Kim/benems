from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import current_user, require_authenticated, require_policy
from apps.identity.api.endpoints import writes
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match, sends_etag, with_etag
from apps.scholarships.api.common import STAFF_WRITES, TAG
from apps.scholarships.api.presenters import cycle_receipt
from apps.scholarships.api.schemas import cycles as s
from apps.scholarships.services import cycles, queries, replays


def _read_again(request: HttpRequest, cycle_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return cycle_receipt(replays.cycle_again(current_user(request), cycle_id, now=timezone.now()))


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


@writes(
    Action.SCHOLARSHIP_MANAGE,
    EndpointSpec(
        "createScholarshipCycle",
        "Set up a cycle as a draft.",
        TAG,
        s.ScholarshipCycleReceipt,
        status=201,
        request=s.ScholarshipCycleCreate,
        errors=(429,),
    ),
    recall=_read_again,
    limit=STAFF_WRITES,
)
def create_cycle(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.ScholarshipCycleCreate)
    cycle = cycles.create_cycle(
        current_user(request),
        label=body.label,
        opens_on=body.opens_on,
        closes_on=body.closes_on,
        min_required_reviews=body.min_required_reviews,
        required_checklist_keys=body.required_checklist_keys,
        owner_committee_id=body.owner_committee_id,
        score_visibility_policy=body.score_visibility_policy,
        now=timezone.now(),
    )
    return cycle_receipt(cycle, 201)


@endpoint(EndpointSpec("getScholarshipCycle", "One scholarship cycle.", TAG, s.ScholarshipCycleResponse, errors=(404,)))
@require_authenticated
@require_policy(Action.SCHOLARSHIP_VIEW)
@sends_etag
def get_cycle(request: HttpRequest, cycle_id: uuid.UUID) -> JsonResponse:
    cycle = queries.get_cycle(current_user(request), cycle_id, now=timezone.now())
    return with_etag(respond(s.ScholarshipCycleResponse.model_validate(cycle)), cycle.version)


@writes(
    Action.SCHOLARSHIP_MANAGE,
    EndpointSpec(
        "updateScholarshipCycle",
        "Change a cycle's name or dates and, before it opens, its review rules.",
        TAG,
        s.ScholarshipCycleReceipt,
        request=s.ScholarshipCyclePatch,
        errors=(404, 429),
    ),
    recall=_read_again,
    versioned=True,
    limit=STAFF_WRITES,
)
def update_cycle(request: HttpRequest, cycle_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipCyclePatch)
    cycle = cycles.update_cycle(
        current_user(request), cycle_id, body.changes(), expected=if_match(request), now=timezone.now()
    )
    return cycle_receipt(cycle)


@writes(
    Action.SCHOLARSHIP_MANAGE,
    EndpointSpec(
        "changeScholarshipCycleState",
        "Close a cycle, or reopen one that was closed.",
        TAG,
        s.ScholarshipCycleReceipt,
        request=s.ScholarshipCycleStateChange,
        errors=(404, 429),
    ),
    recall=_read_again,
    versioned=True,
    step_up=True,
    limit=STAFF_WRITES,
)
def change_cycle_state(request: HttpRequest, cycle_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipCycleStateChange)
    cycle = cycles.transition_cycle(
        current_user(request), cycle_id, body.action, expected=if_match(request), now=timezone.now()
    )
    return cycle_receipt(cycle)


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

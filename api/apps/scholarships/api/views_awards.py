from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import current_user, require_authenticated, require_policy
from apps.identity.api.endpoints import writes
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match, sends_etag, with_etag
from apps.scholarships.api.common import STAFF_WRITES, TAG, staff_searches
from apps.scholarships.api.presenters import award_detail, award_item, award_receipt
from apps.scholarships.api.schemas import awards as s
from apps.scholarships.services import awards, queries, replays


def _read_again(request: HttpRequest, award_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return award_receipt(replays.award_again(current_user(request), award_id, now=timezone.now()))


@endpoint(
    EndpointSpec(
        "listScholarshipAwards",
        "Scholarship awards, newest first.",
        TAG,
        s.ScholarshipAwardListResponse,
        query=s.ScholarshipAwardQuery,
        errors=(428, 429),
    )
)
@require_authenticated
@staff_searches
@require_policy(Action.SCHOLARSHIP_VIEW)
def list_awards(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.ScholarshipAwardQuery)
    rows, next_cursor = queries.list_awards(
        current_user(request),
        queries.AwardFilters(state=query.state, application_id=query.application_id),
        cursor=query.cursor,
        limit=query.limit,
        now=timezone.now(),
    )
    return respond(s.ScholarshipAwardListResponse(items=[award_item(row) for row in rows], next_cursor=next_cursor))


@writes(
    Action.SCHOLARSHIP_MANAGE,
    EndpointSpec(
        "createScholarshipAward",
        "Create the award of an approved application. If-Match names the application's version.",
        TAG,
        s.ScholarshipAwardReceipt,
        status=201,
        request=s.ScholarshipAwardCreate,
        errors=(404, 429),
    ),
    recall=_read_again,
    versioned=True,
    step_up=True,
    limit=STAFF_WRITES,
)
def create_award(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.ScholarshipAwardCreate)
    award = awards.create_award(
        current_user(request),
        body.application_id,
        body.terms(),
        reason=body.reason,
        expected=if_match(request),
        now=timezone.now(),
    )
    return award_receipt(award, 201)


@endpoint(
    EndpointSpec(
        "getScholarshipAward",
        "One award with its terms and history.",
        TAG,
        s.ScholarshipAwardDetailResponse,
        errors=(404, 428),
    )
)
@require_authenticated
@require_policy(Action.SCHOLARSHIP_VIEW)
@sends_etag
def get_award(request: HttpRequest, award_id: uuid.UUID) -> JsonResponse:
    row = queries.get_award(current_user(request), award_id, now=timezone.now())
    return with_etag(respond(award_detail(row)), row.award.version)


@writes(
    Action.SCHOLARSHIP_MANAGE,
    EndpointSpec(
        "updateScholarshipAward",
        "Change an award's dates, conditions or, before it is first active, its amount.",
        TAG,
        s.ScholarshipAwardReceipt,
        request=s.ScholarshipAwardPatch,
        errors=(404, 429),
    ),
    recall=_read_again,
    versioned=True,
    limit=STAFF_WRITES,
)
def update_award(request: HttpRequest, award_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipAwardPatch)
    award = awards.update_award(
        current_user(request), award_id, body.changes(), expected=if_match(request), now=timezone.now()
    )
    return award_receipt(award)


@writes(
    Action.SCHOLARSHIP_MANAGE,
    EndpointSpec(
        "transitionScholarshipAward",
        "Activate, hold, resume, complete or cancel an award.",
        TAG,
        s.ScholarshipAwardReceipt,
        request=s.ScholarshipAwardTransitionRequest,
        errors=(404, 429),
    ),
    recall=_read_again,
    versioned=True,
    step_up=True,
    limit=STAFF_WRITES,
)
def transition_award(request: HttpRequest, award_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipAwardTransitionRequest)
    award = awards.transition_award(
        current_user(request),
        award_id,
        body.action,
        reason=body.reason,
        expected=if_match(request),
        now=timezone.now(),
    )
    return award_receipt(award)

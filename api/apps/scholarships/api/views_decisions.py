from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import current_user, require_authenticated, require_policy
from apps.identity.api.endpoints import writes
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, respond
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match
from apps.scholarships.api.common import STAFF_WRITES, TAG
from apps.scholarships.api.presenters import decision_item, decision_receipt
from apps.scholarships.api.schemas import reviews as s
from apps.scholarships.services import decisions, queries, replays


def _read_again(request: HttpRequest, decision_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return decision_receipt(*replays.decision_again(current_user(request), decision_id, now=timezone.now()))


@endpoint(
    EndpointSpec(
        "listScholarshipDecisions",
        "Every decision on an application, newest first.",
        TAG,
        s.ScholarshipDecisionListResponse,
        errors=(404, 428),
    )
)
@require_authenticated
@require_policy(Action.SCHOLARSHIP_VIEW)
def list_decisions(request: HttpRequest, application_id: uuid.UUID) -> JsonResponse:
    items = queries.list_decisions(current_user(request), application_id, now=timezone.now())
    return respond(s.ScholarshipDecisionListResponse(items=[decision_item(item) for item in items]))


@writes(
    Action.SCHOLARSHIP_DECIDE,
    EndpointSpec(
        "recordScholarshipDecision",
        "Approve or decline an application. If-Match names the application's version.",
        TAG,
        s.ScholarshipDecisionReceipt,
        status=201,
        request=s.ScholarshipDecisionCreate,
        errors=(404, 429),
    ),
    recall=_read_again,
    versioned=True,
    step_up=True,
    limit=STAFF_WRITES,
)
def record_decision(request: HttpRequest, application_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipDecisionCreate)
    recorded = decisions.record_decision(
        current_user(request),
        application_id,
        outcome=body.outcome,
        reason=body.reason,
        case_revision=body.case_revision,
        supporting_review_id=body.supporting_review_id,
        expected=if_match(request),
        now=timezone.now(),
    )
    return decision_receipt(*recorded, status=201)

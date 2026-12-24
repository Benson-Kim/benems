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
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, respond
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match, require_if_match, with_etag
from apps.scholarships.api.common import TAG, case_replay, staff_writes
from apps.scholarships.api.presenters import decision_item
from apps.scholarships.api.schemas import reviews as s
from apps.scholarships.domain.enums import ApplicationState, AwardState, DecisionOutcome
from apps.scholarships.services import decisions, queries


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


@endpoint(
    EndpointSpec(
        "recordScholarshipDecision",
        "Approve or decline an application. If-Match names the application's version.",
        TAG,
        s.ScholarshipDecisionReceipt,
        status=201,
        request=s.ScholarshipDecisionCreate,
        errors=(404, 429),
    )
)
@require_authenticated
@staff_writes
@require_policy(Action.SCHOLARSHIP_DECIDE)
@require_step_up_mfa()
@require_if_match
@idempotent_endpoint(replay_guard=case_replay("application_id"))
def record_decision(request: HttpRequest, application_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipDecisionCreate)
    decision, app, award = decisions.record_decision(
        current_user(request),
        application_id,
        outcome=body.outcome,
        reason=body.reason,
        case_revision=body.case_revision,
        supporting_review_id=body.supporting_review_id,
        expected=if_match(request),
        now=timezone.now(),
    )
    receipt = s.ScholarshipDecisionReceipt(
        id=decision.pk,
        application_id=app.pk,
        application_state=ApplicationState(app.state),
        outcome=DecisionOutcome(decision.outcome),
        revision_number=decision.revision_number,
        award_state=AwardState(award.state) if award else None,
        version=app.version,
    )
    return with_etag(respond(receipt, status=201), app.version)

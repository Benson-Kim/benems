from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import current_user, idempotent_endpoint, require_authenticated, require_policy
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, respond
from apps.identity.domain.policy import Action
from apps.platform.domain.errors import ValidationError
from apps.platform.http.etag import if_match, require_if_match, with_etag
from apps.scholarships.api.common import TAG, case_replay, recusal_replay, staff_writes
from apps.scholarships.api.presenters import assignment_item, assignment_receipt
from apps.scholarships.api.schemas import reviews as s
from apps.scholarships.domain.enums import ApplicationState, AssignmentCommand
from apps.scholarships.services import queries, reviews


@endpoint(
    EndpointSpec(
        "listScholarshipReviewAssignments",
        "The reviewers of an application and, for those who assign them, who else could review it.",
        TAG,
        s.ScholarshipAssignmentListResponse,
        errors=(404, 428),
    )
)
@require_authenticated
@require_policy(Action.SCHOLARSHIP_VIEW)
def list_assignments(request: HttpRequest, application_id: uuid.UUID) -> JsonResponse:
    found = queries.list_assignments(current_user(request), application_id, now=timezone.now())
    return respond(
        s.ScholarshipAssignmentListResponse(
            items=[assignment_item(row) for row in found.items],
            eligible_reviewers=[s.ScholarshipEligibleReviewer.model_validate(row) for row in found.eligible_reviewers],
        )
    )


@endpoint(
    EndpointSpec(
        "changeScholarshipReviewAssignment",
        "Assign a reviewer to an application, or remove one. If-Match names the application's version.",
        TAG,
        s.ScholarshipAssignmentReceipt,
        request=s.ScholarshipAssignmentChange,
        errors=(404, 429),
    )
)
@require_authenticated
@staff_writes
@require_policy(Action.SCHOLARSHIP_MANAGE)
@require_if_match
@idempotent_endpoint(replay_guard=case_replay("application_id"))
def change_assignment(request: HttpRequest, application_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipAssignmentChange)
    user, expected, now = current_user(request), if_match(request), timezone.now()
    if body.action == AssignmentCommand.ASSIGN:
        assignment, app = reviews.assign_reviewer(user, application_id, body.reviewer_id, expected=expected, now=now)
    elif body.reason is None:
        raise ValidationError("Give a reason for removing this reviewer.")
    else:
        assignment, app = reviews.remove_reviewer(
            user, application_id, body.reviewer_id, reason=body.reason, expected=expected, now=now
        )
    return with_etag(respond(assignment_receipt(assignment, app, version=app.version)), app.version)


@endpoint(
    EndpointSpec(
        "declareScholarshipConflict",
        "Declare a reviewer's conflict of interest. This is permanent. If-Match names the assignment's version.",
        TAG,
        s.ScholarshipAssignmentReceipt,
        status=201,
        request=s.ScholarshipConflictCreate,
        errors=(404, 429),
    )
)
@require_authenticated
@staff_writes
@require_policy(Action.SCHOLARSHIP_VIEW)
@require_if_match
@idempotent_endpoint(replay_guard=recusal_replay)
def declare_conflict(request: HttpRequest, application_id: uuid.UUID, assignment_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipConflictCreate)
    assignment, app = reviews.declare_conflict(
        current_user(request),
        application_id,
        assignment_id,
        reason=body.reason,
        application_version=body.expected_application_version,
        expected=if_match(request),
        now=timezone.now(),
    )
    return with_etag(
        respond(assignment_receipt(assignment, app, version=assignment.version), status=201), assignment.version
    )


@endpoint(
    EndpointSpec(
        "recuseFromScholarshipApplication",
        "Declare your own conflict of interest with an application, at any stage. This is permanent.",
        TAG,
        s.ScholarshipRecusalReceipt,
        status=201,
        request=s.ScholarshipRecusalCreate,
        errors=(404, 429),
    )
)
@require_authenticated
@staff_writes
@require_policy(Action.SCHOLARSHIP_VIEW)
@require_if_match
@idempotent_endpoint(replay_guard=recusal_replay)
def recuse_self(request: HttpRequest, application_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipRecusalCreate)
    conflict, app = reviews.recuse_self(
        current_user(request), application_id, reason=body.reason, expected=if_match(request), now=timezone.now()
    )
    receipt = s.ScholarshipRecusalReceipt(
        id=conflict.pk, application_id=app.pk, user_id=conflict.user_id, version=app.version
    )
    return with_etag(respond(receipt, status=201), app.version)


@endpoint(
    EndpointSpec(
        "submitScholarshipReview",
        "Recommend on the case as it stands. If-Match names the assignment's version.",
        TAG,
        s.ScholarshipReviewReceipt,
        status=201,
        request=s.ScholarshipReviewCreate,
        errors=(404, 429),
    )
)
@require_authenticated
@staff_writes
@require_policy(Action.SCHOLARSHIP_RECOMMEND)
@require_if_match
@idempotent_endpoint(replay_guard=case_replay("application_id"))
def submit_review(request: HttpRequest, assignment_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipReviewCreate)
    review, assignment, app = reviews.submit_review(
        current_user(request),
        assignment_id,
        recommendation=body.recommendation,
        rationale=body.rationale,
        case_revision=body.case_revision,
        application_version=body.expected_application_version,
        expected=if_match(request),
        now=timezone.now(),
    )
    receipt = s.ScholarshipReviewReceipt(
        id=review.pk,
        application_id=app.pk,
        application_state=ApplicationState(app.state),
        application_version=app.version,
        assignment_id=assignment.pk,
        revision_number=review.revision_number,
        version=assignment.version,
    )
    return with_etag(respond(receipt, status=201), assignment.version)

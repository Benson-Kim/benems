from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import current_user, require_authenticated, require_policy
from apps.identity.api.endpoints import writes
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, respond
from apps.identity.domain.policy import Action
from apps.platform.domain.errors import ValidationError
from apps.platform.http.etag import if_match
from apps.scholarships.api.common import STAFF_WRITES, TAG
from apps.scholarships.api.presenters import (
    assignment_item,
    assignment_receipt,
    conflict_receipt,
    recusal_receipt,
    review_receipt,
)
from apps.scholarships.api.schemas import reviews as s
from apps.scholarships.domain.enums import AssignmentCommand
from apps.scholarships.services import queries, replays, reviews
from apps.scholarships.services.replays import standing_of


def _read_assignment_again(request: HttpRequest, _: None, /, *, application_id: uuid.UUID) -> JsonResponse:
    """The receipt has no id of its own; the request, which a retry repeats, names the reviewer."""
    reviewer_id = parse_body(request, s.ScholarshipAssignmentChange).reviewer_id
    return assignment_receipt(
        *replays.assignment_again(current_user(request), application_id, reviewer_id, now=timezone.now())
    )


def _read_conflict_again(
    request: HttpRequest, _: None, /, *, application_id: uuid.UUID, assignment_id: uuid.UUID
) -> JsonResponse:
    return conflict_receipt(
        *replays.declared_conflict_again(current_user(request), application_id, assignment_id, now=timezone.now())
    )


def _read_recusal_again(request: HttpRequest, _: uuid.UUID, /, *, application_id: uuid.UUID) -> JsonResponse:
    return recusal_receipt(replays.recusal_again(current_user(request), application_id, now=timezone.now()))


def _read_review_again(request: HttpRequest, review_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return review_receipt(*replays.review_again(current_user(request), review_id, now=timezone.now()))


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


@writes(
    Action.SCHOLARSHIP_MANAGE,
    EndpointSpec(
        "changeScholarshipReviewAssignment",
        "Assign a reviewer to an application, or remove one. If-Match names the application's version.",
        TAG,
        s.ScholarshipAssignmentReceipt,
        request=s.ScholarshipAssignmentChange,
        errors=(404, 429),
    ),
    recall=_read_assignment_again,
    versioned=True,
    limit=STAFF_WRITES,
)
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
    return assignment_receipt(assignment, standing_of(app))


@writes(
    Action.SCHOLARSHIP_VIEW,
    EndpointSpec(
        "declareScholarshipConflict",
        "Declare a reviewer's conflict of interest. This is permanent. If-Match names the assignment's version.",
        TAG,
        s.ScholarshipAssignmentReceipt,
        status=201,
        request=s.ScholarshipConflictCreate,
        errors=(404, 429),
    ),
    recall=_read_conflict_again,
    versioned=True,
    limit=STAFF_WRITES,
)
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
    return conflict_receipt(assignment, standing_of(app), 201)


@writes(
    Action.SCHOLARSHIP_VIEW,
    EndpointSpec(
        "recuseFromScholarshipApplication",
        "Declare your own conflict of interest with an application, at any stage. This is permanent.",
        TAG,
        s.ScholarshipRecusalReceipt,
        status=201,
        request=s.ScholarshipRecusalCreate,
        errors=(404, 429),
    ),
    recall=_read_recusal_again,
    versioned=True,
    limit=STAFF_WRITES,
)
def recuse_self(request: HttpRequest, application_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipRecusalCreate)
    conflict, _ = reviews.recuse_self(
        current_user(request), application_id, reason=body.reason, expected=if_match(request), now=timezone.now()
    )
    return recusal_receipt(conflict, 201)


@writes(
    Action.SCHOLARSHIP_RECOMMEND,
    EndpointSpec(
        "submitScholarshipReview",
        "Recommend on the case as it stands. If-Match names the assignment's version.",
        TAG,
        s.ScholarshipReviewReceipt,
        status=201,
        request=s.ScholarshipReviewCreate,
        errors=(404, 429),
    ),
    recall=_read_review_again,
    versioned=True,
    limit=STAFF_WRITES,
)
def submit_review(request: HttpRequest, assignment_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipReviewCreate)
    submitted = reviews.submit_review(
        current_user(request),
        assignment_id,
        recommendation=body.recommendation,
        rationale=body.rationale,
        case_revision=body.case_revision,
        application_version=body.expected_application_version,
        expected=if_match(request),
        now=timezone.now(),
    )
    return review_receipt(*submitted, status=201)

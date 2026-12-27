"""Reviewers and their recommendations."""

from __future__ import annotations

import uuid
from datetime import datetime

from apps.identity.domain.policy import Action, AuthorizationContext, PolicyDecision, evaluate_policy
from apps.identity.models import AppUser
from apps.identity.services.authorization import load_whole_actor
from apps.platform.domain.errors import NotFoundError, ValidationError
from apps.platform.http.etag import IfMatch
from apps.scholarships.domain import rules
from apps.scholarships.domain.enums import AssignmentState, Recommendation
from apps.scholarships.domain.errors import InvalidTransitionError, StaleCaseError
from apps.scholarships.models import (
    ReviewAssignment,
    ScholarshipApplication,
    ScholarshipConflict,
    ScholarshipReview,
)
from apps.scholarships.services.case_text import seal
from apps.scholarships.services.context import (
    APPLICATION,
    Caller,
    LockedCase,
    Notice,
    finish,
    informed_people,
    lock_case,
    recused_people,
    staff_applications,
    writing,
)

REVIEWER_ASSIGNED = "scholarship.reviewer_assigned"
CONFLICT_RECORDED = "scholarship.conflict_recorded"


def may_review(user: AppUser, now: datetime) -> bool:
    """Whether the person holds live organization-wide authority to recommend."""
    if user.access_refusal() is not None:
        return False
    return evaluate_policy(load_whole_actor(user), Action.SCHOLARSHIP_RECOMMEND, AuthorizationContext(now=now)).allowed


def _reassess(case: LockedCase) -> None:
    app = case.application
    app.move_to(rules.reassess(app.facts, case.evidence()), case.caller.now)
    case.save()


def assign_reviewer(
    user: AppUser, application_id: uuid.UUID, reviewer_id: uuid.UUID, *, expected: IfMatch, now: datetime
) -> tuple[ReviewAssignment, ScholarshipApplication]:
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SCHOLARSHIP_MANAGE)
        case = lock_case(caller, application_id, staff_applications)
        app = case.application
        expected.check(app.version)
        if reviewer_id == user.pk:
            raise InvalidTransitionError("Ask another coordinator to assign you.")
        assignment = next((row for row in case.assignments if row.reviewer_id == reviewer_id), None)
        active = sum(row.state == AssignmentState.ASSIGNED for row in case.assignments)
        rules.check_can_assign(app.facts, active, AssignmentState(assignment.state) if assignment else None)
        with caller.elevated():
            reviewer = AppUser.objects.filter(pk=reviewer_id).first()
            recused = reviewer_id in recused_people(app)
            informed = reviewer_id in informed_people(app, now)
        if reviewer is None or recused or not may_review(reviewer, now):
            raise ValidationError("Choose someone with review authority and no conflict of interest.")
        if informed:
            raise InvalidTransitionError(
                "This person's access already opens a score or a recommendation on this application, so they cannot "
                "add their own. Choose someone who only reviews."
            )
        if assignment is None:
            assignment = ReviewAssignment(application=app, reviewer=reviewer, assigned_by=user, assigned_at=now)
            case.assignments.append(assignment)
        else:
            assignment.return_to_review(user, now)
        with caller.elevated():
            assignment.save()
        _reassess(case)
        finish(
            caller,
            decision,
            "scholarship.reviewer.assign",
            APPLICATION,
            app.pk,
            {"assignment_id": str(assignment.pk), "reviewer_id": str(reviewer_id), "state": app.state},
            application_id=app.pk,
            notices=[Notice(REVIEWER_ASSIGNED, reviewer_id)],
        )
        return assignment, app


def remove_reviewer(
    user: AppUser,
    application_id: uuid.UUID,
    reviewer_id: uuid.UUID,
    *,
    reason: str,
    expected: IfMatch,
    now: datetime,
) -> tuple[ReviewAssignment, ScholarshipApplication]:
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SCHOLARSHIP_MANAGE)
        case = lock_case(caller, application_id, staff_applications)
        app = case.application
        expected.check(app.version)
        assignment = next((row for row in case.assignments if row.reviewer_id == reviewer_id), None)
        if assignment is None:
            raise ValidationError("This person is not a reviewer of this application.")
        if reviewer_id == user.pk:
            raise InvalidTransitionError(
                "Ask another coordinator to remove you, or declare a conflict of interest if you have one."
            )
        rules.check_can_remove(app.facts, AssignmentState(assignment.state))
        assignment.remove(user, seal(app, reason), now)
        with caller.elevated():
            assignment.save()
        _reassess(case)
        finish(
            caller,
            decision,
            "scholarship.reviewer.remove",
            APPLICATION,
            app.pk,
            {"assignment_id": str(assignment.pk), "reviewer_id": str(reviewer_id), "state": app.state},
        )
        return assignment, app


def _lock_assignment(
    caller: Caller, application_id: uuid.UUID, assignment_id: uuid.UUID, expected: IfMatch, application_version: int
) -> tuple[LockedCase, ReviewAssignment]:
    case = lock_case(caller, application_id, staff_applications)
    assignment = next((row for row in case.assignments if row.pk == assignment_id), None)
    if assignment is None:
        raise NotFoundError("Assignment not found.")
    expected.check(assignment.version)
    if case.application.version != application_version:
        raise StaleCaseError()
    return case, assignment


def declare_conflict(
    user: AppUser,
    application_id: uuid.UUID,
    assignment_id: uuid.UUID,
    *,
    reason: str,
    application_version: int,
    expected: IfMatch,
    now: datetime,
) -> tuple[ReviewAssignment, ScholarshipApplication]:
    """Recuse a reviewer for good: by the reviewer, or by someone who manages the application for them."""
    with writing(user, now) as caller:
        mine = ReviewAssignment.objects.filter(
            pk=assignment_id, application_id=application_id, reviewer_id=user.pk
        ).exists()
        decision = caller.authorize(Action.SCHOLARSHIP_RECOMMEND if mine else Action.SCHOLARSHIP_MANAGE)
        case, assignment = _lock_assignment(caller, application_id, assignment_id, expected, application_version)
        app = case.application
        rules.check_can_declare_conflict(AssignmentState(assignment.state))
        _recuse(case, decision, assignment.reviewer_id, assignment, reason)
        return assignment, app


def recuse_self(
    user: AppUser, application_id: uuid.UUID, *, reason: str, expected: IfMatch, now: datetime
) -> tuple[ScholarshipConflict, ScholarshipApplication]:
    """Step away from a case for good, at any stage and whether or not one was asked to review it."""
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SCHOLARSHIP_VIEW)
        case = lock_case(caller, application_id, staff_applications)
        expected.check(case.application.version)
        assignment = next((row for row in case.assignments if row.reviewer_id == user.pk), None)
        return _recuse(case, decision, user.pk, assignment, reason), case.application


def _recuse(
    case: LockedCase, decision: PolicyDecision, person: uuid.UUID, assignment: ReviewAssignment | None, reason: str
) -> ScholarshipConflict:
    caller, app = case.caller, case.application
    sealed_reason = seal(app, reason)
    if assignment is not None:
        assignment.recuse(sealed_reason, caller.now)
    app.move_to(rules.reassess(app.facts, case.evidence(recusing=person)), caller.now)
    with caller.elevated():
        conflict = ScholarshipConflict.objects.create(
            application=app,
            user_id=person,
            declared_by=caller.user,
            reason=sealed_reason,
            declared_at=caller.now,
            application_state=app.state,
            application_version=app.version,
        )
        if assignment is not None:
            assignment.save()
    case.save()
    finish(
        caller,
        decision,
        "scholarship.conflict.declare",
        APPLICATION,
        app.pk,
        {
            "assignment_id": str(assignment.pk) if assignment else "",
            "conflict_id": str(conflict.pk),
            "person_id": str(person),
            "state": app.state,
        },
        application_id=app.pk,
        notices=[Notice(CONFLICT_RECORDED, person)] if person != caller.user.pk else [],
    )
    return conflict


def submit_review(
    user: AppUser,
    assignment_id: uuid.UUID,
    *,
    recommendation: Recommendation,
    rationale: str,
    case_revision: int,
    application_version: int,
    expected: IfMatch,
    now: datetime,
) -> tuple[ScholarshipReview, ReviewAssignment, ScholarshipApplication]:
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SCHOLARSHIP_RECOMMEND)
        application_id = (
            ReviewAssignment.objects.filter(pk=assignment_id, reviewer_id=user.pk)
            .values_list("application_id", flat=True)
            .first()
        )
        if application_id is None:
            raise NotFoundError("Assignment not found.")
        case, assignment = _lock_assignment(caller, application_id, assignment_id, expected, application_version)
        app = case.application
        with caller.elevated():
            latest = ScholarshipReview.objects.filter(assignment=assignment).order_by("-revision_number").first()
        rules.check_can_review(
            app.facts, AssignmentState(assignment.state), case_revision, latest.revision_number if latest else None
        )
        review = ScholarshipReview(
            assignment=assignment,
            application=app,
            reviewer=user,
            revision_number=case_revision,
            recommendation=recommendation.value,
            rationale=seal(app, rationale),
            supersedes=latest,
            submitted_at=now,
        )
        review.save(force_insert=True)
        _reassess(case)
        finish(
            caller,
            decision,
            "scholarship.review.submit",
            APPLICATION,
            app.pk,
            {
                "assignment_id": str(assignment.pk),
                "review_id": str(review.pk),
                "recommendation": review.recommendation,
                "revision": case_revision,
                "state": app.state,
            },
        )
        return review, assignment, app

"""How the staff views show what the services return."""

from __future__ import annotations

from django.http import JsonResponse

from apps.identity.api.endpoints import versioned_response
from apps.identity.models import AppUser
from apps.scholarships.api.schemas import applications as a
from apps.scholarships.api.schemas import awards as w
from apps.scholarships.api.schemas import cycles as c
from apps.scholarships.api.schemas import reviews as r
from apps.scholarships.domain.enums import (
    ApplicationSource,
    ApplicationState,
    AssignmentState,
    AwardAction,
    AwardState,
    ChecklistStatus,
    DatePrecision,
    DecisionOutcome,
    DecisionSource,
    HoldKind,
    Recommendation,
    RevisionKind,
)
from apps.scholarships.models import (
    ReviewAssignment,
    ScholarshipApplication,
    ScholarshipAward,
    ScholarshipConflict,
    ScholarshipCycle,
    ScholarshipDecision,
    ScholarshipReview,
)
from apps.scholarships.services.queries import ApplicationDetail, ApplicationRow, AwardRow, person_name
from apps.scholarships.services.replays import Standing


def _name(user: AppUser | None) -> str:
    return person_name(user) if user else ""


def application_item(row: ApplicationRow) -> a.ScholarshipApplicationItem:
    app = row.application
    return a.ScholarshipApplicationItem(
        id=app.pk,
        reference_code=app.reference_code,
        cycle_id=app.cycle_id,
        cycle_label=app.cycle.label,
        graduate_id=app.beneficiary_id,
        graduate_name=row.graduate_name,
        course_label=app.course_label,
        state=ApplicationState(app.state),
        received_on=app.received_on,
        is_assigned_to_me=row.is_assigned_to_me,
        version=app.version,
        created_at=app.created_at,
        updated_at=app.updated_at,
    )


def assignment_item(row: ReviewAssignment) -> r.ScholarshipAssignmentItem:
    return r.ScholarshipAssignmentItem(
        id=row.pk,
        reviewer_id=row.reviewer_id,
        reviewer_name=person_name(row.reviewer),
        state=AssignmentState(row.state),
        assigned_at=row.assigned_at,
        conflict_declared_at=row.conflict_declared_at,
        conflict_reason=row.conflict_reason,
        removed_at=row.removed_at,
        removal_reason=row.removal_reason,
        version=row.version,
    )


def _review(review: ScholarshipReview, *, is_current: bool, may_follow_a_score: bool) -> r.ScholarshipReviewItem:
    return r.ScholarshipReviewItem(
        id=review.pk,
        assignment_id=review.assignment_id,
        reviewer_id=review.reviewer_id,
        reviewer_name=person_name(review.reviewer),
        revision_number=review.revision_number,
        is_current=is_current,
        may_follow_a_score=may_follow_a_score,
        recommendation=Recommendation(review.recommendation),
        rationale=review.rationale,
        submitted_at=review.submitted_at,
    )


def decision_item(decision: ScholarshipDecision) -> r.ScholarshipDecisionItem:
    return r.ScholarshipDecisionItem(
        id=decision.pk,
        revision_number=decision.revision_number,
        outcome=DecisionOutcome(decision.outcome),
        decided_by_id=decision.decided_by_id,
        decided_by_name=_name(decision.decided_by),
        decided_at=decision.decided_at,
        decided_on=decision.decided_on,
        date_precision=DatePrecision(decision.date_precision),
        source=DecisionSource(decision.source),
        supporting_review_id=decision.supporting_review_id,
        supersedes_id=decision.supersedes_id,
        reason=decision.reason,
    )


def application_detail(detail: ApplicationDetail) -> a.ScholarshipApplicationDetailResponse:
    app = detail.application
    return a.ScholarshipApplicationDetailResponse(
        id=app.pk,
        reference_code=app.reference_code,
        cycle_id=app.cycle_id,
        cycle_label=app.cycle.label,
        min_required_reviews=app.cycle.min_required_reviews,
        graduate_id=app.beneficiary_id,
        graduate_name=detail.graduate_name,
        enrollment_id=app.enrollment_id,
        enrollment_label=detail.enrollment_label,
        course_label=app.course_label,
        state=ApplicationState(app.state),
        source=ApplicationSource(app.source),
        current_revision=app.current_revision,
        current_material_revision=app.current_material_revision,
        received_on=app.received_on,
        predecessor_application_id=app.predecessor_application_id,
        withdrawal_reason=app.withdrawal_reason,
        decisions_enabled=detail.decisions_enabled,
        open_question=detail.open_question,
        checklist=[
            a.ScholarshipChecklistItem(
                item_key=item.item_key,
                is_required=item.is_required,
                status=ChecklistStatus(item.status),
                evidence_ref=item.evidence_ref,
                verified_by_name=_name(item.verified_by),
                verified_at=item.verified_at,
            )
            for item in detail.checklist
        ],
        revisions=[
            a.ScholarshipRevisionItem(
                revision_number=revision.revision_number,
                kind=RevisionKind(revision.kind),
                is_material=revision.is_material,
                course_label=revision.course_label_snapshot,
                summary=revision.summary,
                created_by_name=person_name(revision.created_by),
                created_at=revision.created_at,
            )
            for revision in detail.revisions
        ],
        assignments=[assignment_item(row) for row in detail.assignments],
        reviews=[
            _review(
                item,
                is_current=item.pk in detail.current_review_ids,
                may_follow_a_score=item.pk in detail.informed_review_ids,
            )
            for item in detail.reviews
        ],
        award=w.ScholarshipAwardBrief.model_validate(detail.award) if detail.award else None,
        viewer=a.ScholarshipViewer.model_validate(detail.viewer),
        version=app.version,
        created_at=app.created_at,
        updated_at=app.updated_at,
    )


def award_item(row: AwardRow) -> w.ScholarshipAwardItem:
    award, app = row.award, row.award.application
    return w.ScholarshipAwardItem(
        id=award.pk,
        application_id=app.pk,
        reference_code=app.reference_code,
        graduate_id=app.beneficiary_id,
        graduate_name=row.graduate_name,
        course_label=app.course_label,
        state=AwardState(award.state),
        hold_kind=HoldKind(award.hold_kind),
        activated_at=award.activated_at,
        starts_on=award.starts_on,
        ends_on=award.ends_on,
        amount_minor=award.amount_minor,
        currency=award.currency,
        version=award.version,
        created_at=award.created_at,
    )


def award_detail(row: AwardRow) -> w.ScholarshipAwardDetailResponse:
    return w.ScholarshipAwardDetailResponse(
        **award_item(row).model_dump(),
        conditions=row.award.conditions,
        history=[
            w.ScholarshipAwardStep(
                sequence=step.sequence,
                action=AwardAction(step.action),
                from_state=step.from_state,
                to_state=AwardState(step.to_state),
                reason=step.reason,
                actor_name=person_name(step.actor),
                created_at=step.created_at,
            )
            for step in row.history
        ],
    )


# --- Receipts: what a change is answered with ------------------------------------------------------


def application_receipt(app: ScholarshipApplication, status: int = 200) -> JsonResponse:
    return versioned_response(a.ScholarshipApplicationReceipt.model_validate(app), app.version, status)


def award_receipt(award: ScholarshipAward, status: int = 200) -> JsonResponse:
    return versioned_response(w.ScholarshipAwardReceipt.model_validate(award), award.version, status)


def cycle_receipt(cycle: ScholarshipCycle, status: int = 200) -> JsonResponse:
    return versioned_response(c.ScholarshipCycleReceipt.model_validate(cycle), cycle.version, status)


def _about_assignment(assignment: ReviewAssignment, case: Standing, version: int, status: int) -> JsonResponse:
    receipt = r.ScholarshipAssignmentReceipt(
        application_id=assignment.application_id,
        application_state=case.state,
        application_version=case.version,
        assignment_id=assignment.pk,
        assignment_state=AssignmentState(assignment.state),
        assignment_version=assignment.version,
        reviewer_id=assignment.reviewer_id,
        version=version,
    )
    return versioned_response(receipt, version, status)


def assignment_receipt(assignment: ReviewAssignment, case: Standing) -> JsonResponse:
    return _about_assignment(assignment, case, case.version, 200)


def conflict_receipt(assignment: ReviewAssignment, case: Standing, status: int = 200) -> JsonResponse:
    return _about_assignment(assignment, case, assignment.version, status)


def recusal_receipt(conflict: ScholarshipConflict, status: int = 200) -> JsonResponse:
    receipt = r.ScholarshipRecusalReceipt(
        id=conflict.pk,
        application_id=conflict.application_id,
        user_id=conflict.user_id,
        version=conflict.application_version,
    )
    return versioned_response(receipt, conflict.application_version, status)


def review_receipt(
    review: ScholarshipReview, assignment: ReviewAssignment, app: ScholarshipApplication, status: int = 200
) -> JsonResponse:
    receipt = r.ScholarshipReviewReceipt(
        id=review.pk,
        application_id=app.pk,
        application_state=ApplicationState(app.state),
        application_version=app.version,
        assignment_id=assignment.pk,
        revision_number=review.revision_number,
        version=assignment.version,
    )
    return versioned_response(receipt, assignment.version, status)


def decision_receipt(
    decision: ScholarshipDecision, app: ScholarshipApplication, award: ScholarshipAward | None, status: int = 200
) -> JsonResponse:
    receipt = r.ScholarshipDecisionReceipt(
        id=decision.pk,
        application_id=app.pk,
        application_state=ApplicationState(app.state),
        outcome=DecisionOutcome(decision.outcome),
        revision_number=decision.revision_number,
        award_state=AwardState(award.state) if award else None,
        version=app.version,
    )
    return versioned_response(receipt, app.version, status)

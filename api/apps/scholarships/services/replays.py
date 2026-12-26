"""What a retried write is answered with: the record as it is by then, for someone who may still open it."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import NamedTuple

from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import NotFoundError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.scholarships.domain.enums import ApplicationState
from apps.scholarships.models import (
    BeneficiaryFactAttestation,
    EligibilityContestRequest,
    ReviewAssignment,
    RubricAmendmentRequest,
    RubricVersion,
    ScholarshipApplication,
    ScholarshipAward,
    ScholarshipConflict,
    ScholarshipCycle,
    ScholarshipDecision,
    ScholarshipReview,
)
from apps.scholarships.services.context import (
    APPLICATION,
    BENEFICIARY,
    CYCLE,
    Caller,
    has_cycle_conflict,
    linked_people,
    own_applications,
    staff_applications,
    staff_awards,
    writing,
)


class Standing(NamedTuple):
    """Where a case stands, as far as the person asking may know."""

    state: ApplicationState
    version: int


def standing_of(app: ScholarshipApplication) -> Standing:
    return Standing(ApplicationState(app.state), app.version)


def _sent_again(caller: Caller, resource_type: str, resource_id: uuid.UUID, **metadata: bool) -> None:
    """Count the answer towards the caller's reading limits, which may refuse it, and record that it was sent."""
    guard_sensitive_read(actor_id=caller.user.pk, resource_type=resource_type, record_ids=[resource_id], now=caller.now)
    record_audit_event(
        action="scholarship.replay",
        resource_type=resource_type,
        resource_id=str(resource_id),
        outcome="success",
        actor_id=caller.user.pk,
        metadata=metadata,
    )


def _open_case(caller: Caller, application_id: uuid.UUID) -> ScholarshipApplication:
    app = staff_applications(caller).filter(pk=application_id).first()
    if app is None:
        raise NotFoundError("Application not found.")
    _sent_again(caller, APPLICATION, app.pk, as_graduate=False)
    return app


def case_again(user: AppUser, application_id: uuid.UUID, *, now: datetime) -> ScholarshipApplication:
    with writing(user, now) as caller:
        return _open_case(caller, application_id)


def own_case_again(user: AppUser, application_id: uuid.UUID, *, now: datetime) -> ScholarshipApplication:
    with writing(user, now) as caller:
        app = own_applications(caller).filter(pk=application_id).first()
        if app is None:
            raise NotFoundError("Application not found.")
        _sent_again(caller, APPLICATION, app.pk, as_graduate=True)
        return app


def cycle_again(user: AppUser, cycle_id: uuid.UUID, *, now: datetime) -> ScholarshipCycle:
    with writing(user, now) as caller:
        caller.authorize(Action.SCHOLARSHIP_MANAGE)
        cycle = ScholarshipCycle.objects.filter(pk=cycle_id).first()
        if cycle is None:
            raise NotFoundError("Scholarship cycle not found.")
        _sent_again(caller, CYCLE, cycle.pk)
        return cycle


def rubric_again(user: AppUser, rubric_id: uuid.UUID, *, now: datetime) -> RubricVersion:
    with writing(user, now) as caller:
        caller.authorize(Action.SCHOLARSHIP_MANAGE)
        rubric = RubricVersion.objects.filter(pk=rubric_id).first()
        if rubric is None:
            raise NotFoundError("These rules are not part of this cycle.")
        _sent_again(caller, CYCLE, rubric.cycle_id)
        return rubric


def amendment_again(user: AppUser, amendment_id: uuid.UUID, *, now: datetime) -> RubricAmendmentRequest:
    """Row security closes it to anyone who has a conflict in the cycle by now."""
    with writing(user, now) as caller:
        caller.authorize(Action.SCHOLARSHIP_MANAGE)
        amendment = RubricAmendmentRequest.objects.filter(pk=amendment_id).first()
        if amendment is None or has_cycle_conflict(amendment.cycle_id):
            raise NotFoundError("Amendment not found.")
        _sent_again(caller, CYCLE, amendment.cycle_id)
        return amendment


def attestation_again(user: AppUser, attestation_id: uuid.UUID, *, now: datetime) -> BeneficiaryFactAttestation:
    with writing(user, now) as caller:
        caller.authorize(Action.SCHOLARSHIP_MANAGE)
        row = BeneficiaryFactAttestation.objects.filter(pk=attestation_id, attested_by=user).first()
        with caller.elevated():
            is_linked = row is not None and user.pk in linked_people(row.beneficiary_id)
        if row is None or is_linked:
            raise NotFoundError("Attestation not found.")
        _sent_again(caller, BENEFICIARY, row.beneficiary_id)
        return row


def contest_again(
    user: AppUser, contest_id: uuid.UUID, *, as_graduate: bool, now: datetime
) -> EligibilityContestRequest:
    with writing(user, now) as caller:
        with caller.elevated():
            contest = EligibilityContestRequest.objects.filter(pk=contest_id).first()
        audience = own_applications if as_graduate else staff_applications
        if contest is None or not audience(caller).filter(pk=contest.application_id).exists():
            raise NotFoundError("Request not found.")
        _sent_again(caller, APPLICATION, contest.application_id, as_graduate=as_graduate)
        return contest


def award_again(user: AppUser, award_id: uuid.UUID, *, now: datetime) -> ScholarshipAward:
    with writing(user, now) as caller:
        award = staff_awards(caller).filter(pk=award_id).first()
        if award is None:
            raise NotFoundError("Award not found.")
        _open_case(caller, award.application_id)
        return award


def decision_again(
    user: AppUser, decision_id: uuid.UUID, *, now: datetime
) -> tuple[ScholarshipDecision, ScholarshipApplication, ScholarshipAward | None]:
    with writing(user, now) as caller:
        decision = ScholarshipDecision.objects.filter(pk=decision_id).first()
        if decision is None:
            raise NotFoundError("Decision not found.")
        app = _open_case(caller, decision.application_id)
        return decision, app, staff_awards(caller).filter(application_id=app.pk).first()


def review_again(
    user: AppUser, review_id: uuid.UUID, *, now: datetime
) -> tuple[ScholarshipReview, ReviewAssignment, ScholarshipApplication]:
    with writing(user, now) as caller:
        review = ScholarshipReview.objects.filter(pk=review_id, reviewer_id=user.pk).first()
        if review is None:
            raise NotFoundError("Recommendation not found.")
        app = _open_case(caller, review.application_id)
        return review, ReviewAssignment.objects.get(pk=review.assignment_id), app


def assignment_again(
    user: AppUser, application_id: uuid.UUID, reviewer_id: uuid.UUID, *, now: datetime
) -> tuple[ReviewAssignment, Standing]:
    with writing(user, now) as caller:
        app = _open_case(caller, application_id)
        assignment = ReviewAssignment.objects.filter(application_id=app.pk, reviewer_id=reviewer_id).first()
        if assignment is None:
            raise NotFoundError("Assignment not found.")
        return assignment, standing_of(app)


def _own_conflict(caller: Caller, application_id: uuid.UUID) -> ScholarshipConflict | None:
    """Read with system rights: declaring a conflict closes the case, and with it the conflict, to the caller."""
    with caller.elevated():
        return ScholarshipConflict.objects.filter(application_id=application_id, user_id=caller.user.pk).first()


def _still_on_scholarships(caller: Caller, application_id: uuid.UUID) -> None:
    caller.authorize(Action.SCHOLARSHIP_VIEW)
    _sent_again(caller, APPLICATION, application_id, as_graduate=False)


def recusal_again(user: AppUser, application_id: uuid.UUID, *, now: datetime) -> ScholarshipConflict:
    """The conflict holds how the case stood when it was declared, so nothing that happened later is told."""
    with writing(user, now) as caller:
        conflict = _own_conflict(caller, application_id)
        if conflict is None:
            raise NotFoundError("Application not found.")
        _still_on_scholarships(caller, application_id)
        return conflict


def declared_conflict_again(
    user: AppUser, application_id: uuid.UUID, assignment_id: uuid.UUID, *, now: datetime
) -> tuple[ReviewAssignment, Standing]:
    """For the reviewer, the case as it stood when they declared it. For whoever declared it for them, as it is."""
    with writing(user, now) as caller:
        with caller.elevated():
            assignment = ReviewAssignment.objects.filter(pk=assignment_id, application_id=application_id).first()
        if assignment is None:
            raise NotFoundError("Assignment not found.")
        if assignment.reviewer_id != user.pk:
            return assignment, standing_of(_open_case(caller, application_id))
        conflict = _own_conflict(caller, application_id)
        if conflict is None:
            raise NotFoundError("Application not found.")
        _still_on_scholarships(caller, application_id)
        return assignment, Standing(ApplicationState(conflict.application_state), conflict.application_version)

"""Recording the outcome of an application."""

from __future__ import annotations

import uuid
from datetime import datetime

from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.http.etag import IfMatch
from apps.scholarships.adapters.policy_gate import policy_gate
from apps.scholarships.domain import rules
from apps.scholarships.domain.enums import DatePrecision, DecisionOutcome, DecisionSource, OpenQuestion
from apps.scholarships.domain.errors import InvalidTransitionError, PolicyRatificationRequiredError
from apps.scholarships.models import (
    ScholarshipApplication,
    ScholarshipAward,
    ScholarshipDecision,
)
from apps.scholarships.services.awards import apply_move
from apps.scholarships.services.case_text import seal
from apps.scholarships.services.context import (
    APPLICATION,
    Caller,
    Notice,
    finish,
    graduate_users,
    lock_case,
    open_question,
    staff_applications,
    writing,
)

DECIDED = "scholarship.decided"


def _reconcile_award(caller: Caller, award: ScholarshipAward, decision: ScholarshipDecision) -> None:
    """A live award follows the new decision: it ends with a refusal, and otherwise rests on this approval."""
    outcome = DecisionOutcome(decision.outcome)
    move = rules.reconcile_after_decision(award.facts, outcome)
    if outcome == DecisionOutcome.APPROVED and award.facts.state in rules.LIVE_AWARD:
        award.effective_decision = decision
        if move is None:
            award.touch(caller.now)
            with caller.elevated():
                award.save()
    if move is not None:
        text = "The application was approved again." if outcome == DecisionOutcome.APPROVED else "Declined."
        apply_move(caller, award, move, text, decision)


def _refuse_while_contested(caller: Caller, app: ScholarshipApplication) -> None:
    """A decision settles the result, so a request to look at it again could change nothing afterwards."""
    with caller.elevated():
        question = open_question(app)
    if question == OpenQuestion.NOBODY_CAN_SETTLE:
        raise InvalidTransitionError(
            "This application has an open question that must be settled first, and nobody can settle it now. Another "
            "person needs approver access."
        )
    if question != OpenQuestion.NONE:
        raise InvalidTransitionError("This application has an open question that must be settled first.")


def record_decision(
    user: AppUser,
    application_id: uuid.UUID,
    *,
    outcome: DecisionOutcome,
    reason: str,
    case_revision: int,
    supporting_review_id: uuid.UUID,
    expected: IfMatch,
    now: datetime,
) -> tuple[ScholarshipDecision, ScholarshipApplication, ScholarshipAward | None]:
    with writing(user, now) as caller:
        caller.authorize(Action.SCHOLARSHIP_DECIDE)
        enabled = policy_gate().decisions_enabled()
        if not enabled:
            raise PolicyRatificationRequiredError()
        case = lock_case(caller, application_id, staff_applications)
        app = case.application
        expected.check(app.version)
        evidence = case.evidence()
        authority = caller.authorize(
            Action.SCHOLARSHIP_DECIDE, disallow=evidence.reviewers_since(app.current_material_revision)
        )
        rules.check_can_decide(
            app.facts,
            evidence,
            decider_id=user.pk,
            case_revision=case_revision,
            supporting_review_id=supporting_review_id,
            decisions_enabled=enabled,
        )
        _refuse_while_contested(caller, app)
        award = case.award()
        with caller.elevated():
            latest = ScholarshipDecision.objects.filter(application=app).order_by("-revision_number").first()
        decision = ScholarshipDecision(
            application=app,
            revision_number=case_revision,
            outcome=outcome.value,
            decided_by=user,
            supporting_review_id=supporting_review_id,
            decided_at=now,
            date_precision=DatePrecision.EXACT_TIMESTAMP.value,
            source=DecisionSource.PORTAL.value,
            reason=seal(app, reason),
            supersedes=latest,
            created_at=now,
        )
        decision.save(force_insert=True)
        app.effective_decision = decision
        app.move_to(
            rules.Position(
                rules.decided_state(outcome), app.current_revision, app.current_material_revision, app.received_on
            ),
            now,
        )
        case.save()
        if award is not None:
            _reconcile_award(caller, award, decision)
        finish(
            caller,
            authority,
            "scholarship.decision.record",
            APPLICATION,
            app.pk,
            {
                "decision_id": str(decision.pk),
                "outcome": outcome.value,
                "revision": case_revision,
                "supporting_review_id": str(supporting_review_id),
                "award_state": award.state if award else "",
            },
            application_id=app.pk,
            notices=[Notice(DECIDED, person) for person in graduate_users(caller, app.beneficiary_id)],
        )
        return decision, app, award

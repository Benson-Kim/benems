"""The scholarship rules. Each command takes the facts it needs and returns what must change, or refuses.

Nothing here reads a clock, a setting or a database: callers pass all three in.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from apps.platform.domain.errors import PermissionDeniedError, ValidationError
from apps.platform.domain.money import Currency
from apps.scholarships.domain.enums import (
    ApplicationSource,
    ApplicationState,
    AssignmentState,
    AwardAction,
    AwardCommand,
    AwardState,
    ChecklistStatus,
    CycleCommand,
    CycleState,
    DecisionOutcome,
    HoldKind,
    ReconsiderationAwardAction,
)
from apps.scholarships.domain.errors import (
    CycleClosedError,
    InvalidTransitionError,
    LimitReachedError,
    PolicyRatificationRequiredError,
    ReviewLockedError,
    StaleCaseError,
)

PROGRAMME_TIME = ZoneInfo("Africa/Nairobi")
PROGRAMME_CODE = "PSS"
MAX_REVISIONS_PER_APPLICATION = 50
# Kept back from graduates, so their own edits can never leave staff unable to answer or reopen a case.
REVISIONS_KEPT_FOR_STAFF = 10
MAX_REVIEWERS_PER_APPLICATION = 10
MAX_REQUIRED_REVIEWS = 10
MAX_CHECKLIST_KEYS = 20
AWARD_RECORD_YEARS = 7
# How long the law allows for a person to answer a request to look at an automated result again.
CONTEST_DAYS = 30

UNDECIDED = frozenset(
    {
        ApplicationState.DRAFT,
        ApplicationState.SUBMITTED,
        ApplicationState.UNDER_REVIEW,
        ApplicationState.NEEDS_INFORMATION,
        ApplicationState.DECISION_READY,
    }
)
WITH_GRADUATE = frozenset({ApplicationState.DRAFT, ApplicationState.NEEDS_INFORMATION})
WITH_STAFF = UNDECIDED - WITH_GRADUATE
IN_REVIEW = frozenset({ApplicationState.UNDER_REVIEW, ApplicationState.DECISION_READY})
DECIDED = frozenset({ApplicationState.APPROVED, ApplicationState.DECLINED})
LIVE_AWARD = frozenset({AwardState.PENDING_ACTIVATION, AwardState.ACTIVE, AwardState.ON_HOLD})
SETTLED_ITEMS = frozenset({ChecklistStatus.VERIFIED, ChecklistStatus.WAIVED})


def programme_date(now: datetime) -> date:
    """The calendar day where the programme runs, which starts three hours before the UTC day."""
    if now.tzinfo is None:
        raise ValueError("A naive time has no programme date.")
    return now.astimezone(PROGRAMME_TIME).date()


# --- Cycles ---------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CycleFacts:
    state: CycleState
    opens_on: date | None
    closes_on: date | None

    def takes_applications(self, now: datetime) -> bool:
        today = programme_date(now)
        return (
            self.state == CycleState.OPEN
            and (self.opens_on is None or self.opens_on <= today)
            and (self.closes_on is None or today <= self.closes_on)
        )


def check_cycle_dates(opens_on: date | None, closes_on: date | None) -> None:
    if opens_on is not None and closes_on is not None and opens_on > closes_on:
        raise ValidationError("A cycle cannot close before it opens.")


def move_cycle(state: CycleState, command: CycleCommand) -> CycleState:
    if command == CycleCommand.OPEN and state == CycleState.DRAFT:
        raise InvalidTransitionError("A cycle first opens with its rules, by someone who did not write them.")
    if command == CycleCommand.OPEN and state == CycleState.CLOSED:
        return CycleState.OPEN
    if command == CycleCommand.CLOSE and state == CycleState.OPEN:
        return CycleState.CLOSED
    raise InvalidTransitionError(f"A cycle that is {state.lower()} cannot {command.lower()}.")


def check_first_opening(state: CycleState) -> None:
    if state != CycleState.DRAFT:
        raise InvalidTransitionError("This cycle has already been opened.")


def check_review_rules_editable(state: CycleState) -> None:
    """Applications are judged by the rules they were made under, so these settle when a cycle first opens."""
    if state != CycleState.DRAFT:
        raise InvalidTransitionError("How applications are judged can change only before a cycle opens.")


def check_can_enter(cycle: CycleFacts, source: ApplicationSource, now: datetime) -> None:
    if source == ApplicationSource.HISTORICAL_IMPORT:
        if cycle.state == CycleState.DRAFT:
            raise CycleClosedError("Open the cycle before recording applications in it.")
        return
    if not cycle.takes_applications(now):
        raise CycleClosedError()


# --- Evidence on a case ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ReviewFacts:
    review_id: uuid.UUID
    reviewer_id: uuid.UUID
    revision_number: int
    is_superseded: bool = False
    assignment_state: AssignmentState = AssignmentState.ASSIGNED
    has_conflict: bool = False

    def supports(self, material_revision: int) -> bool:
        """Whether this review counts towards a decision on the case as it stands."""
        return (
            self.revision_number >= material_revision
            and not self.is_superseded
            and self.assignment_state == AssignmentState.ASSIGNED
            and not self.has_conflict
        )


@dataclass(frozen=True, slots=True)
class ChecklistFacts:
    item_key: str
    is_required: bool
    status: ChecklistStatus
    evidence_ref: str = ""


@dataclass(frozen=True, slots=True)
class CaseEvidence:
    """Everything recorded about a case that decides how far it has come."""

    min_required_reviews: int
    active_assignments: int = 0
    reviews: tuple[ReviewFacts, ...] = ()
    checklist: tuple[ChecklistFacts, ...] = ()

    def supporting_reviews(self, material_revision: int) -> tuple[ReviewFacts, ...]:
        return tuple(review for review in self.reviews if review.supports(material_revision))

    def is_ready(self, material_revision: int) -> bool:
        return len(self.supporting_reviews(material_revision)) >= self.min_required_reviews and all(
            item.status in SETTLED_ITEMS for item in self.checklist if item.is_required
        )

    def position(self, material_revision: int) -> ApplicationState:
        """Where a case that is with staff belongs."""
        if self.active_assignments == 0:
            return ApplicationState.SUBMITTED
        if self.is_ready(material_revision):
            return ApplicationState.DECISION_READY
        return ApplicationState.UNDER_REVIEW

    def reviewers_since(self, material_revision: int) -> frozenset[uuid.UUID]:
        """Everyone who judged the current case, including people since removed or superseded."""
        return frozenset(review.reviewer_id for review in self.reviews if review.revision_number >= material_revision)


# --- Applications ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ApplicationFacts:
    state: ApplicationState
    source: ApplicationSource
    current_revision: int
    current_material_revision: int
    course_label: str
    enrollment_id: uuid.UUID | None = None
    predecessor_id: uuid.UUID | None = None
    received_on: date | None = None


@dataclass(frozen=True, slots=True)
class Position:
    """Where an application stands after a command."""

    state: ApplicationState
    current_revision: int
    current_material_revision: int
    received_on: date | None


@dataclass(frozen=True, slots=True)
class Revised:
    position: Position
    is_material: bool


def shown_to_graduate(state: ApplicationState) -> ApplicationState:
    """Graduates are not told that a case has gathered enough recommendations."""
    return ApplicationState.UNDER_REVIEW if state == ApplicationState.DECISION_READY else state


def _refuse(state: ApplicationState, step: str) -> InvalidTransitionError:
    label = shown_to_graduate(state).lower().replace("_", " ")
    return InvalidTransitionError(f"An application that is {label} cannot {step}.")


def _stay(app: ApplicationFacts) -> Position:
    return Position(app.state, app.current_revision, app.current_material_revision, app.received_on)


def _next_revision(app: ApplicationFacts, *, is_material: bool, by_graduate: bool = False) -> Position:
    limit = MAX_REVISIONS_PER_APPLICATION - (REVISIONS_KEPT_FOR_STAFF if by_graduate else 0)
    if app.current_revision >= limit:
        raise LimitReachedError("This application has been changed as many times as it can be.")
    number = app.current_revision + 1
    return replace(
        _stay(app),
        current_revision=number,
        current_material_revision=number if is_material else app.current_material_revision,
    )


def submit(app: ApplicationFacts, cycle: CycleFacts, evidence: CaseEvidence, now: datetime) -> Position:
    """Send a draft, or send back an application that was waiting on information. The second does not need an open
    cycle: the graduate applied in time and was asked for more."""
    if app.state == ApplicationState.DRAFT:
        check_can_enter(cycle, app.source, now)
    elif app.state != ApplicationState.NEEDS_INFORMATION:
        raise _refuse(app.state, "be submitted")
    return replace(
        _stay(app),
        state=evidence.position(app.current_material_revision),
        received_on=app.received_on or programme_date(now),
    )


def request_information(app: ApplicationFacts) -> Position:
    if app.state not in WITH_STAFF:
        raise _refuse(app.state, "be sent back for information")
    return replace(_next_revision(app, is_material=False), state=ApplicationState.NEEDS_INFORMATION)


def record_information(app: ApplicationFacts, evidence: CaseEvidence, *, is_material: bool) -> Position:
    if app.state != ApplicationState.NEEDS_INFORMATION:
        raise _refuse(app.state, "have information recorded")
    revised = _next_revision(app, is_material=is_material)
    return replace(revised, state=evidence.position(revised.current_material_revision))


def withdraw(app: ApplicationFacts) -> Position:
    if app.state not in UNDECIDED:
        raise _refuse(app.state, "be withdrawn")
    return replace(_stay(app), state=ApplicationState.WITHDRAWN)


def check_predecessor(state: ApplicationState) -> None:
    if state in UNDECIDED:
        raise ValidationError("Link only to an earlier application that was decided or withdrawn.")


@dataclass(frozen=True, slots=True)
class CaseContent:
    """What reviewers judge. A change to any of it makes earlier recommendations out of date."""

    course_label: str
    enrollment_id: uuid.UUID | None
    predecessor_id: uuid.UUID | None
    required_items: frozenset[tuple[str, str, str]]

    @staticmethod
    def of(app: ApplicationFacts, checklist: tuple[ChecklistFacts, ...]) -> CaseContent:
        return CaseContent(
            app.course_label,
            app.enrollment_id,
            app.predecessor_id,
            frozenset((item.item_key, item.status.value, item.evidence_ref) for item in checklist if item.is_required),
        )


def check_can_revise(app: ApplicationFacts, *, by_graduate: bool) -> None:
    if app.state not in (WITH_GRADUATE if by_graduate else UNDECIDED):
        raise _refuse(app.state, "be changed")


def revise(
    before: ApplicationFacts,
    after: ApplicationFacts,
    before_checklist: tuple[ChecklistFacts, ...],
    evidence: CaseEvidence,
    *,
    by_graduate: bool,
    declared_material: bool,
) -> Revised:
    """Record a change. ``evidence`` already holds the changed checklist. A caller can declare a small edit
    material, and can never declare a material one small.

    Staff must change something: a material revision that changes nothing would only make the recommendations out
    of date, and let someone who made one decide the case. A graduate's note can itself be the answer to a request."""
    check_can_revise(before, by_graduate=by_graduate)
    if not by_graduate and (before, before_checklist) == (after, evidence.checklist):
        raise ValidationError("This changes nothing on the application.")
    is_material = declared_material or CaseContent.of(before, before_checklist) != CaseContent.of(
        after, evidence.checklist
    )
    position = _next_revision(before, is_material=is_material, by_graduate=by_graduate)
    position = replace(position, received_on=after.received_on)
    if before.state in WITH_STAFF:
        position = replace(position, state=evidence.position(position.current_material_revision))
    return Revised(position, is_material)


def reassess(app: ApplicationFacts, evidence: CaseEvidence) -> Position:
    """Move a case that is with staff to where its evidence now puts it."""
    if app.state not in WITH_STAFF:
        return _stay(app)
    return replace(_stay(app), state=evidence.position(app.current_material_revision))


# --- Reviews --------------------------------------------------------------------------------------


def check_can_assign(app: ApplicationFacts, active_assignments: int, current: AssignmentState | None) -> None:
    if app.state not in WITH_STAFF | {ApplicationState.NEEDS_INFORMATION}:
        raise _refuse(app.state, "take reviewers")
    if current == AssignmentState.CONFLICT_DECLARED:
        raise InvalidTransitionError("This person declared a conflict of interest and cannot review this application.")
    if current == AssignmentState.ASSIGNED:
        raise InvalidTransitionError("This person is already assigned to this application.")
    if active_assignments >= MAX_REVIEWERS_PER_APPLICATION:
        raise LimitReachedError(f"An application takes at most {MAX_REVIEWERS_PER_APPLICATION} reviewers.")


def check_can_remove(app: ApplicationFacts, current: AssignmentState) -> None:
    if app.state not in UNDECIDED:
        raise _refuse(app.state, "change reviewers")
    if current != AssignmentState.ASSIGNED:
        raise InvalidTransitionError("Only an assigned reviewer can be removed.")


def check_can_declare_conflict(current: AssignmentState) -> None:
    if current == AssignmentState.CONFLICT_DECLARED:
        raise InvalidTransitionError("A conflict of interest is already declared.")


def check_can_review(
    app: ApplicationFacts, assignment: AssignmentState, case_revision: int, reviewed_revision: int | None
) -> None:
    """``reviewed_revision`` is the newest revision this reviewer has recommended on. Their recommendation may have
    opened the score to them, so they make another only once what they judged has changed."""
    if assignment != AssignmentState.ASSIGNED:
        raise InvalidTransitionError("Only an assigned reviewer can recommend.")
    if app.state not in IN_REVIEW:
        raise _refuse(app.state, "be reviewed")
    if case_revision != app.current_revision:
        raise StaleCaseError()
    if reviewed_revision is not None and reviewed_revision >= app.current_material_revision:
        raise ReviewLockedError()


# --- Decisions ------------------------------------------------------------------------------------


def check_can_decide(
    app: ApplicationFacts,
    evidence: CaseEvidence,
    *,
    decider_id: uuid.UUID,
    case_revision: int,
    supporting_review_id: uuid.UUID,
    decisions_enabled: bool,
) -> None:
    if not decisions_enabled:
        raise PolicyRatificationRequiredError()
    if decider_id in evidence.reviewers_since(app.current_material_revision):
        raise PermissionDeniedError(
            "You reviewed this application, so another approver must decide it.",
            details={"policy_id": "pol.scholarship.decide.v2:separation-of-duties"},
        )
    if app.state != ApplicationState.DECISION_READY:
        raise _refuse(app.state, "be decided")
    if case_revision != app.current_revision:
        raise StaleCaseError()
    if not evidence.is_ready(app.current_material_revision):
        raise InvalidTransitionError("This application needs more current recommendations before a decision.")
    supporting = {review.review_id for review in evidence.supporting_reviews(app.current_material_revision)}
    if supporting_review_id not in supporting:
        raise ValidationError("Choose a current recommendation to support this decision.")


def decided_state(outcome: DecisionOutcome) -> ApplicationState:
    return ApplicationState.APPROVED if outcome == DecisionOutcome.APPROVED else ApplicationState.DECLINED


def reconsider(app: ApplicationFacts, evidence: CaseEvidence, award: AwardState | None) -> Position:
    if app.state not in DECIDED:
        raise _refuse(app.state, "be reconsidered")
    if award == AwardState.COMPLETED:
        raise InvalidTransitionError("A completed award cannot be reconsidered.")
    revised = _next_revision(app, is_material=True)
    return replace(revised, state=evidence.position(revised.current_material_revision))


# --- Awards ---------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AwardTerms:
    starts_on: date | None = None
    ends_on: date | None = None
    amount_minor: int | None = None
    currency: str = ""
    conditions: str = ""

    def check(self) -> None:
        if self.starts_on is not None and self.ends_on is not None and self.ends_on < self.starts_on:
            raise ValidationError("An award cannot end before it starts.")
        if (self.amount_minor is None) != (self.currency == ""):
            raise ValidationError("Give an amount and its currency together.")
        if self.amount_minor is not None and self.amount_minor <= 0:
            raise ValidationError("The amount must be more than zero.")
        if self.currency and self.currency not in frozenset(Currency):
            raise ValidationError("Choose a supported currency.")

    @property
    def missing_for_activation(self) -> tuple[str, ...]:
        needed: Mapping[str, bool] = {
            "starts_on": self.starts_on is not None,
            "ends_on": self.ends_on is not None,
            "conditions": bool(self.conditions.strip()),
        }
        return tuple(name for name, present in needed.items() if not present)


@dataclass(frozen=True, slots=True)
class AwardFacts:
    state: AwardState
    terms: AwardTerms
    hold_kind: HoldKind = HoldKind.NONE
    pre_hold_state: AwardState | None = None
    activated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class AwardMove:
    action: AwardAction
    state: AwardState
    hold_kind: HoldKind = HoldKind.NONE
    pre_hold_state: AwardState | None = None
    activated_at: datetime | None = None


def approval_to_award(app_state: ApplicationState, decision_id: uuid.UUID | None) -> uuid.UUID:
    """The decision a new award rests on."""
    if app_state != ApplicationState.APPROVED or decision_id is None:
        raise _refuse(app_state, "hold an award")
    return decision_id


def check_award_change(award: AwardFacts, terms: AwardTerms) -> None:
    if award.state not in LIVE_AWARD:
        raise InvalidTransitionError("This award has ended and cannot be changed.")
    terms.check()
    if award.activated_at is None:
        return
    if (terms.amount_minor, terms.currency) != (award.terms.amount_minor, award.terms.currency):
        raise InvalidTransitionError("The amount is fixed once an award has been active.")
    if terms.missing_for_activation:
        raise ValidationError(
            "An award that has been active keeps its dates and conditions.",
            details={"missing": list(terms.missing_for_activation)},
        )


def _hold(award: AwardFacts, kind: HoldKind, action: AwardAction) -> AwardMove:
    return AwardMove(action, AwardState.ON_HOLD, kind, award.state, award.activated_at)


def _release(award: AwardFacts) -> AwardMove:
    if award.pre_hold_state is None:
        raise ValueError("A held award records the state it was held from.")
    return AwardMove(AwardAction.RESUME, award.pre_hold_state, activated_at=award.activated_at)


def _cancel(award: AwardFacts) -> AwardMove:
    return AwardMove(AwardAction.CANCEL, AwardState.CANCELLED, activated_at=award.activated_at)


def move_award(award: AwardFacts, command: AwardCommand, app_state: ApplicationState, now: datetime) -> AwardMove:
    if award.state not in LIVE_AWARD:
        raise InvalidTransitionError("This award has ended and cannot be changed.")
    if command == AwardCommand.CANCEL:
        return _cancel(award)
    if command == AwardCommand.HOLD and award.state != AwardState.ON_HOLD:
        return _hold(award, HoldKind.MANUAL, AwardAction.HOLD)
    # Everything below makes or finishes a running award, which needs an approval in force.
    if app_state != ApplicationState.APPROVED:
        raise InvalidTransitionError("The application is being reconsidered, so its award cannot move on.")
    if command == AwardCommand.ACTIVATE and award.state == AwardState.PENDING_ACTIVATION:
        if award.terms.missing_for_activation:
            raise ValidationError(
                "Add the start date, end date and conditions before activating this award.",
                details={"missing": list(award.terms.missing_for_activation)},
            )
        return AwardMove(AwardAction.ACTIVATE, AwardState.ACTIVE, activated_at=now)
    if command == AwardCommand.RESUME and award.hold_kind == HoldKind.MANUAL:
        return _release(award)
    if command == AwardCommand.COMPLETE and award.state == AwardState.ACTIVE:
        return AwardMove(AwardAction.COMPLETE, AwardState.COMPLETED, activated_at=award.activated_at)
    raise InvalidTransitionError(
        f"An award that is {award.state.lower().replace('_', ' ')} cannot take the step {command.lower()}."
    )


def award_year(ends_on: date) -> int:
    """The financial year an award ends in. The books follow the calendar year."""
    return ends_on.year


def award_records_kept_until(ends_on: date) -> datetime:
    """The first moment an award's records may go: seven full years after the financial year it ends in."""
    return datetime(award_year(ends_on) + 1 + AWARD_RECORD_YEARS, 1, 1, tzinfo=PROGRAMME_TIME)


def contest_due_on(submitted: datetime) -> date:
    return programme_date(submitted) + timedelta(days=CONTEST_DAYS)


def hold_for_reconsideration(award: AwardFacts, action: ReconsiderationAwardAction) -> AwardMove | None:
    """What reopening the decision does to the award; None leaves it alone, as a manual hold must be."""
    if award.state not in LIVE_AWARD:
        return None
    if action == ReconsiderationAwardAction.CANCEL:
        return _cancel(award)
    if award.state == AwardState.ON_HOLD:
        return None
    return _hold(award, HoldKind.RECONSIDERATION, AwardAction.RECONSIDERATION_HOLD)


def end_with_withdrawal(award: AwardFacts) -> AwardMove | None:
    """A withdrawn application is final, so an award left on hold by a reconsideration could never resume."""
    return _cancel(award) if award.state in LIVE_AWARD else None


def reconcile_after_decision(award: AwardFacts, outcome: DecisionOutcome) -> AwardMove | None:
    if award.state not in LIVE_AWARD:
        return None
    if outcome == DecisionOutcome.DECLINED:
        return _cancel(award)
    return _release(award) if award.hold_kind == HoldKind.RECONSIDERATION else None

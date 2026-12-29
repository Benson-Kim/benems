"""The scholarship rules on their own: no database, no clock, no settings."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, date, datetime
from itertools import product

import pytest

from apps.platform.domain.errors import DomainError, PermissionDeniedError, ValidationError
from apps.platform.domain.money import Currency
from apps.scholarships.domain import rules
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

NOW = datetime(2026, 6, 10, 9, 0, tzinfo=UTC)
OPEN = rules.CycleFacts(CycleState.OPEN, date(2026, 6, 1), date(2026, 6, 30))
S = ApplicationState


def case(state: ApplicationState = S.UNDER_REVIEW, **changes: object) -> rules.ApplicationFacts:
    base = rules.ApplicationFacts(
        state=state,
        source=ApplicationSource.PORTAL,
        current_revision=1,
        current_material_revision=1,
        course_label="BSc Nursing",
        received_on=None if state == S.DRAFT else date(2026, 6, 2),
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def review(revision: int = 1, **changes: object) -> rules.ReviewFacts:
    return replace(rules.ReviewFacts(uuid.uuid4(), uuid.uuid4(), revision), **changes)  # type: ignore[arg-type]


def evidence(*reviews: rules.ReviewFacts, needed: int = 1, assigned: int = 1, items: object = ()) -> rules.CaseEvidence:
    return rules.CaseEvidence(needed, assigned, tuple(reviews), tuple(items))  # type: ignore[arg-type]


def item(status: ChecklistStatus, *, required: bool = True, key: str = "transcript") -> rules.ChecklistFacts:
    return rules.ChecklistFacts(key, required, status)


# --- The programme's calendar ---


@pytest.mark.parametrize(
    ("moment", "day"),
    [
        (datetime(2026, 6, 30, 20, 59, 59, tzinfo=UTC), date(2026, 6, 30)),
        (datetime(2026, 6, 30, 21, 0, 0, tzinfo=UTC), date(2026, 7, 1)),
    ],
)
def test_the_programme_day_turns_at_nairobi_midnight(moment: datetime, day: date) -> None:
    assert rules.programme_date(moment) == day
    assert OPEN.takes_applications(moment) is (day <= date(2026, 6, 30))


def test_a_cycle_opens_at_nairobi_midnight() -> None:
    assert not OPEN.takes_applications(datetime(2026, 5, 31, 20, 59, 59, tzinfo=UTC))
    assert OPEN.takes_applications(datetime(2026, 5, 31, 21, 0, 0, tzinfo=UTC))


def test_a_naive_time_is_refused() -> None:
    with pytest.raises(ValueError, match="naive"):
        rules.programme_date(datetime(2026, 6, 1))


# --- Cycles ---

CYCLE_MOVES = {
    (CycleState.CLOSED, CycleCommand.OPEN): CycleState.OPEN,
    (CycleState.OPEN, CycleCommand.CLOSE): CycleState.CLOSED,
}


@pytest.mark.parametrize(("state", "command"), list(product(CycleState, CycleCommand)))
def test_every_cycle_move(state: CycleState, command: CycleCommand) -> None:
    expected = CYCLE_MOVES.get((state, command))
    if expected is None:
        with pytest.raises(InvalidTransitionError):
            rules.move_cycle(state, command)
    else:
        assert rules.move_cycle(state, command) == expected


def test_review_rules_settle_when_a_cycle_opens() -> None:
    rules.check_review_rules_editable(CycleState.DRAFT)
    for state in (CycleState.OPEN, CycleState.CLOSED):
        with pytest.raises(InvalidTransitionError):
            rules.check_review_rules_editable(state)


def test_an_import_enters_a_closed_cycle_but_not_an_unopened_one() -> None:
    closed = replace(OPEN, state=CycleState.CLOSED)
    rules.check_can_enter(closed, ApplicationSource.HISTORICAL_IMPORT, NOW)
    for source in (ApplicationSource.PORTAL, ApplicationSource.STAFF_ENTRY):
        with pytest.raises(CycleClosedError):
            rules.check_can_enter(closed, source, NOW)
    with pytest.raises(CycleClosedError):
        rules.check_can_enter(replace(OPEN, state=CycleState.DRAFT), ApplicationSource.HISTORICAL_IMPORT, NOW)


# --- Readiness ---


@pytest.mark.parametrize("needed", range(1, rules.MAX_REQUIRED_REVIEWS + 1))
def test_readiness_turns_on_exactly_the_required_number(needed: int) -> None:
    short = evidence(*(review() for _ in range(needed - 1)), needed=needed, assigned=needed)
    enough = evidence(*(review() for _ in range(needed)), needed=needed, assigned=needed)
    assert short.position(1) == S.UNDER_REVIEW
    assert enough.position(1) == S.DECISION_READY


@pytest.mark.parametrize(
    "spoiled",
    [
        {"is_superseded": True},
        {"has_conflict": True},
        {"assignment_state": AssignmentState.REMOVED},
        {"assignment_state": AssignmentState.CONFLICT_DECLARED},
        {"revision_number": 1},
    ],
)
def test_a_spoiled_review_does_not_count(spoiled: dict[str, object]) -> None:
    good = review(2)
    assert evidence(good).is_ready(2)
    assert not evidence(replace(good, **spoiled)).is_ready(2)  # type: ignore[arg-type]


@pytest.mark.parametrize("status", list(ChecklistStatus))
def test_required_items_must_be_settled(status: ChecklistStatus) -> None:
    settled = status in rules.SETTLED_ITEMS
    assert evidence(review(), items=[item(status)]).is_ready(1) is settled
    assert evidence(review(), items=[item(status, required=False)]).is_ready(1)


def test_a_case_nobody_reviews_waits_as_submitted() -> None:
    assert evidence(assigned=0).position(1) == S.SUBMITTED


# --- Application moves ---


@pytest.mark.parametrize("state", list(S))
def test_submit(state: ApplicationState) -> None:
    app = case(state)
    if state not in (S.DRAFT, S.NEEDS_INFORMATION):
        with pytest.raises(InvalidTransitionError):
            rules.submit(app, OPEN, evidence(assigned=0), NOW)
        return
    moved = rules.submit(app, OPEN, evidence(assigned=0), NOW)
    assert moved.state == S.SUBMITTED
    assert moved.received_on == (app.received_on or date(2026, 6, 10))


def test_answering_a_request_does_not_need_an_open_cycle() -> None:
    closed = replace(OPEN, state=CycleState.CLOSED)
    with pytest.raises(CycleClosedError):
        rules.submit(case(S.DRAFT), closed, evidence(assigned=0), NOW)
    assert rules.submit(case(S.NEEDS_INFORMATION), closed, evidence(), NOW).state == S.UNDER_REVIEW


@pytest.mark.parametrize("state", list(S))
def test_request_information(state: ApplicationState) -> None:
    if state in (S.SUBMITTED, S.UNDER_REVIEW, S.DECISION_READY):
        moved = rules.request_information(case(state))
        assert (moved.state, moved.current_revision, moved.current_material_revision) == (S.NEEDS_INFORMATION, 2, 1)
    else:
        with pytest.raises(InvalidTransitionError):
            rules.request_information(case(state))


@pytest.mark.parametrize("state", list(S))
def test_record_information(state: ApplicationState) -> None:
    done = evidence(review(1))
    if state != S.NEEDS_INFORMATION:
        with pytest.raises(InvalidTransitionError):
            rules.record_information(case(state), done, is_material=False)
        return
    assert rules.record_information(case(state), done, is_material=False).state == S.DECISION_READY
    assert rules.record_information(case(state), done, is_material=True).state == S.UNDER_REVIEW


@pytest.mark.parametrize("state", list(S))
def test_withdraw(state: ApplicationState) -> None:
    if state in rules.UNDECIDED:
        assert rules.withdraw(case(state)).state == S.WITHDRAWN
    else:
        with pytest.raises(InvalidTransitionError):
            rules.withdraw(case(state))


# --- Revisions and materiality ---


def _revise(before: rules.ApplicationFacts, after: rules.ApplicationFacts, **options: object) -> rules.Revised:
    settings: dict[str, object] = {"by_graduate": False, "declared_material": False, **options}
    found = settings.pop("evidence", evidence(review(1)))
    items = settings.pop("before_items", ())
    return rules.revise(before, after, items, found, **settings)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "change",
    [{"course_label": "BSc Midwifery"}, {"enrollment_id": uuid.uuid4()}, {"predecessor_id": uuid.uuid4()}],
)
def test_a_changed_case_is_material_whatever_the_caller_says(change: dict[str, object]) -> None:
    before = case(S.DECISION_READY)
    revised = _revise(before, replace(before, **change))  # type: ignore[arg-type]
    assert revised.is_material
    assert revised.position == rules.Position(S.UNDER_REVIEW, 2, 2, before.received_on)


def _optional_item_change() -> dict[str, object]:
    was, becomes = item(ChecklistStatus.RECEIVED, required=False), item(ChecklistStatus.VERIFIED, required=False)
    return {"before_items": (was,), "evidence": evidence(review(1), items=[becomes])}


def test_a_small_edit_keeps_recommendations_unless_declared_material() -> None:
    before, small = case(S.DECISION_READY), _optional_item_change()
    assert _revise(before, before, **small).position.state == S.DECISION_READY
    assert not _revise(before, before, **small).is_material
    assert _revise(before, before, **small, declared_material=True).position.state == S.UNDER_REVIEW


@pytest.mark.parametrize("declared", [True, False])
def test_only_a_graduate_may_answer_without_changing_the_case(declared: bool) -> None:
    before = case(S.NEEDS_INFORMATION)
    with pytest.raises(ValidationError):
        _revise(before, before, declared_material=declared)
    assert _revise(before, before, by_graduate=True, declared_material=declared).is_material is declared


@pytest.mark.parametrize("required", [True, False])
def test_only_required_checklist_items_are_material(required: bool) -> None:
    before = case(S.UNDER_REVIEW)
    was, becomes = item(ChecklistStatus.RECEIVED, required=required), item(ChecklistStatus.VERIFIED, required=required)
    revised = _revise(before, before, before_items=(was,), evidence=evidence(review(1), items=[becomes]))
    assert revised.is_material is required


@pytest.mark.parametrize("state", list(S))
def test_who_may_revise_when(state: ApplicationState) -> None:
    for by_graduate, allowed in ((True, rules.WITH_GRADUATE), (False, rules.UNDECIDED)):
        if state in allowed:
            changed = _revise(case(state), case(state, course_label="BSc Law"), by_graduate=by_graduate)
            assert changed.position.current_revision == 2
        else:
            with pytest.raises(InvalidTransitionError):
                _revise(case(state), case(state), by_graduate=by_graduate)


def test_the_revision_limit() -> None:
    last = case(S.UNDER_REVIEW, current_revision=rules.MAX_REVISIONS_PER_APPLICATION - 1)
    full = replace(last, current_revision=rules.MAX_REVISIONS_PER_APPLICATION)
    change = _optional_item_change()
    assert _revise(last, last, **change).position.current_revision == rules.MAX_REVISIONS_PER_APPLICATION
    with pytest.raises(LimitReachedError):
        _revise(full, full, **change)


def test_graduates_cannot_use_up_the_revisions_staff_need() -> None:
    graduate_limit = rules.MAX_REVISIONS_PER_APPLICATION - rules.REVISIONS_KEPT_FOR_STAFF
    full = case(S.NEEDS_INFORMATION, current_revision=graduate_limit)
    with pytest.raises(LimitReachedError):
        _revise(full, full, by_graduate=True)
    assert _revise(full, full, **_optional_item_change()).position.current_revision == graduate_limit + 1


def test_a_refusal_never_says_a_case_is_ready_for_a_decision() -> None:
    with pytest.raises(InvalidTransitionError) as refusal:
        rules.submit(case(S.DECISION_READY), OPEN, evidence(), NOW)
    assert "under review" in refusal.value.message


@pytest.mark.parametrize("state", list(S))
def test_a_predecessor_is_a_finished_application(state: ApplicationState) -> None:
    if state in rules.UNDECIDED:
        with pytest.raises(ValidationError):
            rules.check_predecessor(state)
    else:
        rules.check_predecessor(state)


# --- Reviewers and reviews ---


def test_the_reviewer_limit() -> None:
    rules.check_can_assign(case(S.SUBMITTED), rules.MAX_REVIEWERS_PER_APPLICATION - 1, None)
    with pytest.raises(LimitReachedError):
        rules.check_can_assign(case(S.SUBMITTED), rules.MAX_REVIEWERS_PER_APPLICATION, None)


def test_a_removed_reviewer_can_return_and_a_conflicted_one_cannot() -> None:
    rules.check_can_assign(case(), 0, AssignmentState.REMOVED)
    for state in (AssignmentState.CONFLICT_DECLARED, AssignmentState.ASSIGNED):
        with pytest.raises(InvalidTransitionError):
            rules.check_can_assign(case(), 0, state)
    with pytest.raises(InvalidTransitionError):
        rules.check_can_declare_conflict(AssignmentState.CONFLICT_DECLARED)
    with pytest.raises(InvalidTransitionError):
        rules.check_can_remove(case(), AssignmentState.REMOVED)


@pytest.mark.parametrize("state", list(S))
def test_reviews_are_taken_only_while_in_review(state: ApplicationState) -> None:
    if state in rules.IN_REVIEW:
        rules.check_can_review(case(state), AssignmentState.ASSIGNED, 1, None)
    else:
        with pytest.raises(InvalidTransitionError):
            rules.check_can_review(case(state), AssignmentState.ASSIGNED, 1, None)


def test_a_review_names_the_current_revision_and_stands_until_a_material_change() -> None:
    app = case(current_revision=3, current_material_revision=2)
    rules.check_can_review(app, AssignmentState.ASSIGNED, 3, 1)
    with pytest.raises(StaleCaseError):
        rules.check_can_review(app, AssignmentState.ASSIGNED, 2, None)
    for reviewed in (2, 3):
        with pytest.raises(ReviewLockedError):
            rules.check_can_review(app, AssignmentState.ASSIGNED, 3, reviewed)
    with pytest.raises(InvalidTransitionError):
        rules.check_can_review(app, AssignmentState.REMOVED, 3, None)


# --- Decisions ---


def _decide(app: rules.ApplicationFacts, found: rules.CaseEvidence, **changes: object) -> None:
    values: dict[str, object] = {
        "decider_id": uuid.uuid4(),
        "case_revision": app.current_revision,
        "supporting_review_id": found.reviews[0].review_id if found.reviews else uuid.uuid4(),
        "decisions_enabled": True,
        **changes,
    }
    rules.check_can_decide(app, found, **values)  # type: ignore[arg-type]


def test_a_ready_case_can_be_decided_by_someone_who_did_not_review_it() -> None:
    _decide(case(S.DECISION_READY), evidence(review()))


def test_the_policy_gate_comes_first() -> None:
    with pytest.raises(PolicyRatificationRequiredError):
        _decide(case(S.DRAFT), evidence(), decisions_enabled=False)


@pytest.mark.parametrize("state", [AssignmentState.ASSIGNED, AssignmentState.REMOVED])
def test_whoever_reviewed_the_case_cannot_decide_it(state: AssignmentState) -> None:
    theirs = review(assignment_state=state)
    with pytest.raises(PermissionDeniedError):
        _decide(case(S.DECISION_READY), evidence(review(), theirs), decider_id=theirs.reviewer_id)


def test_a_review_of_an_earlier_case_does_not_bar_its_author() -> None:
    old = review(1)
    app = case(S.DECISION_READY, current_revision=2, current_material_revision=2)
    fresh = review(2)
    _decide(app, evidence(fresh, old), decider_id=old.reviewer_id)


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"case_revision": 9}, StaleCaseError),
        ({"supporting_review_id": uuid.uuid4()}, ValidationError),
    ],
)
def test_a_decision_needs_the_current_case_and_a_current_review(
    change: dict[str, object], error: type[DomainError]
) -> None:
    with pytest.raises(error):
        _decide(case(S.DECISION_READY), evidence(review()), **change)


@pytest.mark.parametrize("state", [s for s in S if s != S.DECISION_READY])
def test_only_a_ready_case_takes_a_decision(state: ApplicationState) -> None:
    with pytest.raises(InvalidTransitionError):
        _decide(case(state), evidence(review()))


# --- Awards ---

TERMS = rules.AwardTerms(date(2026, 9, 1), date(2027, 8, 31), 500_000, "KES", "Report each term.")
A = AwardState


def award(state: AwardState, kind: HoldKind = HoldKind.NONE, before: AwardState | None = None) -> rules.AwardFacts:
    ran = state in (A.ACTIVE, A.COMPLETED) or before == A.ACTIVE
    return rules.AwardFacts(state, TERMS, kind, before, NOW if ran else None)


AWARD_MOVES = {
    (A.PENDING_ACTIVATION, AwardCommand.ACTIVATE): A.ACTIVE,
    (A.PENDING_ACTIVATION, AwardCommand.HOLD): A.ON_HOLD,
    (A.PENDING_ACTIVATION, AwardCommand.CANCEL): A.CANCELLED,
    (A.ACTIVE, AwardCommand.HOLD): A.ON_HOLD,
    (A.ACTIVE, AwardCommand.COMPLETE): A.COMPLETED,
    (A.ACTIVE, AwardCommand.CANCEL): A.CANCELLED,
    (A.ON_HOLD, AwardCommand.RESUME): A.ACTIVE,
    (A.ON_HOLD, AwardCommand.CANCEL): A.CANCELLED,
}


@pytest.mark.parametrize(("state", "command"), list(product(A, AwardCommand)))
def test_every_award_move(state: AwardState, command: AwardCommand) -> None:
    held = award(state, HoldKind.MANUAL, A.ACTIVE) if state == A.ON_HOLD else award(state)
    expected = AWARD_MOVES.get((state, command))
    if expected is None:
        with pytest.raises(InvalidTransitionError):
            rules.move_award(held, command, S.APPROVED, NOW)
    else:
        assert rules.move_award(held, command, S.APPROVED, NOW).state == expected


@pytest.mark.parametrize("before", [A.PENDING_ACTIVATION, A.ACTIVE])
def test_a_hold_remembers_where_it_came_from(before: AwardState) -> None:
    move = rules.move_award(award(before), AwardCommand.HOLD, S.APPROVED, NOW)
    assert (move.hold_kind, move.pre_hold_state) == (HoldKind.MANUAL, before)
    resumed = rules.move_award(award(A.ON_HOLD, HoldKind.MANUAL, before), AwardCommand.RESUME, S.APPROVED, NOW)
    assert (resumed.state, resumed.hold_kind, resumed.pre_hold_state) == (before, HoldKind.NONE, None)


def test_nobody_resumes_an_award_past_an_open_reconsideration() -> None:
    held = award(A.ON_HOLD, HoldKind.RECONSIDERATION, A.ACTIVE)
    with pytest.raises(InvalidTransitionError):
        rules.move_award(held, AwardCommand.RESUME, S.APPROVED, NOW)
    manual = award(A.ON_HOLD, HoldKind.MANUAL, A.ACTIVE)
    with pytest.raises(InvalidTransitionError):
        rules.move_award(manual, AwardCommand.RESUME, S.UNDER_REVIEW, NOW)


@pytest.mark.parametrize("missing", ["starts_on", "ends_on", "conditions"])
def test_activation_names_what_is_missing(missing: str) -> None:
    empty = "" if missing == "conditions" else None
    pending = replace(award(A.PENDING_ACTIVATION), terms=replace(TERMS, **{missing: empty}))  # type: ignore[arg-type]
    with pytest.raises(ValidationError) as refusal:
        rules.move_award(pending, AwardCommand.ACTIVATE, S.APPROVED, NOW)
    assert refusal.value.details == {"missing": [missing]}


def test_the_first_activation_date_never_moves() -> None:
    first = datetime(2026, 1, 1, tzinfo=UTC)
    active = replace(award(A.ACTIVE), activated_at=first)
    held = rules.move_award(active, AwardCommand.HOLD, S.APPROVED, NOW)
    assert held.activated_at == first
    again = replace(active, state=A.ON_HOLD, hold_kind=held.hold_kind, pre_hold_state=held.pre_hold_state)
    for command in (AwardCommand.RESUME, AwardCommand.CANCEL):
        assert rules.move_award(again, command, S.APPROVED, NOW).activated_at == first


@pytest.mark.parametrize("before", [A.PENDING_ACTIVATION, A.ACTIVE])
def test_reconsideration_holds_a_live_award_and_approval_gives_it_back(before: AwardState) -> None:
    hold = rules.hold_for_reconsideration(award(before), ReconsiderationAwardAction.HOLD)
    assert hold is not None
    assert (hold.action, hold.hold_kind) == (AwardAction.RECONSIDERATION_HOLD, HoldKind.RECONSIDERATION)
    held = award(A.ON_HOLD, HoldKind.RECONSIDERATION, before)
    back = rules.reconcile_after_decision(held, DecisionOutcome.APPROVED)
    assert back is not None
    assert back.state == before


def test_a_manual_hold_survives_reconsideration_and_approval() -> None:
    manual = award(A.ON_HOLD, HoldKind.MANUAL, A.ACTIVE)
    assert rules.hold_for_reconsideration(manual, ReconsiderationAwardAction.HOLD) is None
    assert rules.reconcile_after_decision(manual, DecisionOutcome.APPROVED) is None


@pytest.mark.parametrize("kind", [HoldKind.MANUAL, HoldKind.RECONSIDERATION])
def test_declining_on_reconsideration_cancels_a_live_award(kind: HoldKind) -> None:
    move = rules.reconcile_after_decision(award(A.ON_HOLD, kind, A.ACTIVE), DecisionOutcome.DECLINED)
    assert move is not None
    assert move.state == A.CANCELLED


def test_reconsidering_can_cancel_and_never_touches_an_ended_award() -> None:
    cancelled = rules.hold_for_reconsideration(award(A.ACTIVE), ReconsiderationAwardAction.CANCEL)
    assert cancelled is not None
    assert cancelled.state == A.CANCELLED
    for state in (A.COMPLETED, A.CANCELLED):
        assert rules.hold_for_reconsideration(award(state), ReconsiderationAwardAction.CANCEL) is None
        assert rules.reconcile_after_decision(award(state), DecisionOutcome.DECLINED) is None


def test_withdrawing_ends_a_live_award_only() -> None:
    held = rules.end_with_withdrawal(award(A.ON_HOLD, HoldKind.RECONSIDERATION, A.ACTIVE))
    assert held is not None
    assert held.state == A.CANCELLED
    assert rules.end_with_withdrawal(award(A.COMPLETED)) is None


@pytest.mark.parametrize("state", list(S))
def test_reconsider(state: ApplicationState) -> None:
    old = evidence(review(1))
    if state not in rules.DECIDED:
        with pytest.raises(InvalidTransitionError):
            rules.reconsider(case(state), old, None)
        return
    moved = rules.reconsider(case(state), old, A.ACTIVE)
    assert (moved.state, moved.current_revision, moved.current_material_revision) == (S.UNDER_REVIEW, 2, 2)
    with pytest.raises(InvalidTransitionError):
        rules.reconsider(case(state), old, A.COMPLETED)


@pytest.mark.parametrize(
    "terms",
    [
        replace(TERMS, ends_on=date(2026, 8, 31)),
        replace(TERMS, currency=""),
        replace(TERMS, amount_minor=None),
        replace(TERMS, amount_minor=0),
        replace(TERMS, currency="UGX"),
    ],
)
def test_impossible_terms_are_refused(terms: rules.AwardTerms) -> None:
    with pytest.raises(ValidationError):
        terms.check()


@pytest.mark.parametrize("currency", list(Currency))
def test_an_award_may_be_in_every_currency_a_pool_can_hold(currency: Currency) -> None:
    replace(TERMS, currency=currency.value).check()


def test_money_is_fixed_once_active() -> None:
    pending, active = award(A.PENDING_ACTIVATION), award(A.ACTIVE)
    richer = replace(TERMS, amount_minor=600_000)
    rules.check_award_change(pending, richer)
    rules.check_award_change(active, replace(TERMS, ends_on=date(2027, 12, 1)))
    with pytest.raises(InvalidTransitionError):
        rules.check_award_change(active, richer)
    with pytest.raises(ValidationError):
        rules.check_award_change(active, replace(TERMS, conditions=" "))
    with pytest.raises(InvalidTransitionError):
        rules.check_award_change(award(A.CANCELLED), TERMS)

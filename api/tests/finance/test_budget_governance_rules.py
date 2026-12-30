from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import date
from itertools import product

import pytest

from apps.finance.domain.budget_governance import (
    MAX_VARIANCE_BPS,
    BudgetHierarchyLevel,
    BudgetStatus,
    EncumbranceEventKind,
    LineFigures,
    PoolRestrictionSpec,
    Reservation,
    RestrictionKind,
    Spending,
    VirementTier,
    after_virement,
    check_override,
    check_parent,
    check_subject,
    move_budget,
    require_spendable,
    virement_tier,
)
from apps.finance.domain.enums import BudgetCategory
from apps.finance.domain.errors import BudgetExceededError, InvalidTransitionError, PoolRestrictionError
from apps.finance.domain.rules import MAX_MINOR
from apps.platform.domain.errors import ConflictError, ValidationError

LINE = LineFigures(original_approved_minor=100_000, approved_minor=100_000)
HERE, ELSEWHERE = uuid.uuid4(), uuid.uuid4()
JANUARY, JUNE, DECEMBER = date(2027, 1, 1), date(2027, 6, 1), date(2027, 12, 31)


def test_a_budget_is_submitted_then_ratified_and_never_leaves_closed() -> None:
    assert move_budget(BudgetStatus.DRAFT, BudgetStatus.PENDING_RATIFICATION) is BudgetStatus.PENDING_RATIFICATION
    for start, target in [(BudgetStatus.DRAFT, BudgetStatus.ACTIVE), (BudgetStatus.ACTIVE, BudgetStatus.DRAFT)]:
        with pytest.raises(InvalidTransitionError):
            move_budget(start, target)
    for target in BudgetStatus:
        with pytest.raises(InvalidTransitionError):
            move_budget(BudgetStatus.CLOSED, target)


@pytest.mark.parametrize(("status", "on"), [(BudgetStatus.FROZEN, JUNE), (BudgetStatus.ACTIVE, date(2028, 1, 1))])
def test_money_is_only_committed_on_an_active_budget_within_its_dates(status: BudgetStatus, on: date) -> None:
    require_spendable(BudgetStatus.ACTIVE, JANUARY, DECEMBER, DECEMBER)
    with pytest.raises(ConflictError):
        require_spendable(status, JANUARY, DECEMBER, on)


def test_a_budget_sits_below_a_higher_level_and_names_its_subject() -> None:
    check_parent(BudgetHierarchyLevel.EVENT, BudgetHierarchyLevel.COMMITTEE)
    with pytest.raises(ValidationError):
        check_parent(BudgetHierarchyLevel.EVENT, BudgetHierarchyLevel.SCHOOL)
    check_subject(BudgetHierarchyLevel.SCHOOL, HERE)
    check_subject(BudgetHierarchyLevel.COMMITTEE, None)
    for level, subject in [(BudgetHierarchyLevel.SCHOOL, None), (BudgetHierarchyLevel.COMMITTEE, HERE)]:
        with pytest.raises(ValidationError):
            check_subject(level, subject)


def test_headroom_counts_what_is_reserved_and_what_is_spent() -> None:
    line = replace(LINE, variance_override_minor=10_000, encumbered_minor=60_000, disbursed_minor=30_000)
    assert line.headroom_minor == 20_000
    line.require_headroom(20_000)
    with pytest.raises(BudgetExceededError) as refused:
        line.require_headroom(20_001)
    assert refused.value.details == {"headroom_minor": 20_000}


def test_overrides_add_up_to_no_more_than_fifteen_percent() -> None:
    check_override(LINE, 15_000)
    check_override(replace(LINE, variance_override_minor=10_000), 5_000)
    for held, asked in [(0, 15_001), (10_000, 5_001)]:
        with pytest.raises(ConflictError):
            check_override(replace(LINE, variance_override_minor=held), asked)


def test_the_limits_hold_for_the_largest_amounts() -> None:
    largest = LineFigures(MAX_MINOR, MAX_MINOR)
    check_override(largest, MAX_MINOR * MAX_VARIANCE_BPS // 10_000)
    with pytest.raises(ConflictError):
        check_override(largest, MAX_MINOR * MAX_VARIANCE_BPS // 10_000 + 1)


@pytest.mark.parametrize(
    ("same", "earlier", "amount", "tier"),
    [
        (True, 0, 10_000, VirementTier.INTRA_MINOR),
        (True, 0, 10_001, VirementTier.INTRA_MAJOR),
        (True, 6_000, 4_001, VirementTier.INTRA_MAJOR),
        (True, 6_000, 4_000, VirementTier.INTRA_MINOR),
        (False, 0, 1, VirementTier.CROSS_COMMITTEE),
    ],
)
def test_earlier_moves_count_towards_the_tier(same: bool, earlier: int, amount: int, tier: VirementTier) -> None:
    source = replace(LINE, cumulative_virement_out_minor=earlier)
    found = virement_tier(same_committee=same, source=source, amount_minor=amount, minor_virement_max_minor=50_000)
    assert found is tier


def test_a_small_share_above_the_money_limit_is_a_major_move() -> None:
    found = virement_tier(same_committee=True, source=LINE, amount_minor=5_001, minor_virement_max_minor=5_000)
    assert found is VirementTier.INTRA_MAJOR


def test_a_virement_takes_only_what_is_uncommitted_and_never_an_override() -> None:
    source = replace(LINE, variance_override_minor=5_000, encumbered_minor=70_000)
    assert after_virement(source, LINE, 30_000) == (70_000, 130_000)
    with pytest.raises(BudgetExceededError):
        after_virement(source, LINE, 30_001)


def test_a_line_that_gives_money_away_keeps_its_override_within_the_limit() -> None:
    source = replace(LINE, variance_override_minor=15_000)
    with pytest.raises(ConflictError):
        after_virement(source, LINE, 1)


def test_a_reservation_is_paid_or_released_until_nothing_is_left() -> None:
    held = Reservation(100, 100).take(EncumbranceEventKind.DISBURSED, 60)
    done = held.take(EncumbranceEventKind.RELEASED, 40)
    assert done == Reservation(100, 0, disbursed_minor=60, released_minor=40)
    with pytest.raises(ValidationError):
        held.take(EncumbranceEventKind.RELEASED, 41)
    with pytest.raises(InvalidTransitionError):
        done.take(EncumbranceEventKind.RELEASED, 1)


def _spending(
    committee: uuid.UUID | None = HERE, category: BudgetCategory | None = BudgetCategory.MEALS, on: date = JUNE
) -> Spending:
    return Spending(committee, category, on)


RESTRICTED = PoolRestrictionSpec(
    RestrictionKind.DONOR_RESTRICTED_PURPOSE,
    allowed_committee_ids=frozenset({HERE}),
    allowed_categories=frozenset({BudgetCategory.MEALS}),
    max_admin_overhead_bps=1_000,
    available_from=JANUARY,
    expires_on=DECEMBER,
).check()


@pytest.mark.parametrize(
    "use",
    [
        _spending(committee=ELSEWHERE),
        _spending(committee=None),
        _spending(category=BudgetCategory.TRAVEL),
        _spending(category=None),
        _spending(on=date(2026, 12, 31)),
        _spending(on=date(2028, 1, 1)),
    ],
)
def test_restricted_money_refuses_other_uses_and_unknown_ones(use: Spending) -> None:
    RESTRICTED.require_allows(_spending())
    PoolRestrictionSpec().require_allows(use)
    with pytest.raises(PoolRestrictionError):
        RESTRICTED.require_allows(use)


def test_overhead_stays_within_its_share_of_what_came_in() -> None:
    RESTRICTED.require_overhead(overhead_minor=1_000, received_minor=10_000)
    with pytest.raises(PoolRestrictionError):
        RESTRICTED.require_overhead(overhead_minor=1_001, received_minor=10_000)


@pytest.mark.parametrize(
    "wrong",
    [
        PoolRestrictionSpec(expires_on=JUNE),
        PoolRestrictionSpec(RestrictionKind.DONOR_RESTRICTED_PURPOSE, expires_on=JUNE),
        PoolRestrictionSpec(RestrictionKind.DONOR_RESTRICTED_TIME, allowed_committee_ids=frozenset({HERE})),
        PoolRestrictionSpec(RestrictionKind.BOARD_DESIGNATED, max_admin_overhead_bps=10_001),
        PoolRestrictionSpec(RestrictionKind.DONOR_RESTRICTED_TIME, available_from=JUNE, expires_on=JANUARY),
    ],
)
def test_a_restriction_says_what_it_restricts(wrong: PoolRestrictionSpec) -> None:
    with pytest.raises(ValidationError):
        wrong.check()


def test_moving_money_never_loosens_any_condition() -> None:
    assert RESTRICTED.may_move_into(RESTRICTED)
    assert PoolRestrictionSpec().may_move_into(PoolRestrictionSpec())
    looser = [
        PoolRestrictionSpec(),
        replace(RESTRICTED, kind=RestrictionKind.BOARD_DESIGNATED),
        replace(RESTRICTED, allowed_committee_ids=frozenset()),
        replace(RESTRICTED, allowed_committee_ids=frozenset({HERE, ELSEWHERE})),
        replace(RESTRICTED, allowed_categories=frozenset()),
        replace(RESTRICTED, max_admin_overhead_bps=None),
        replace(RESTRICTED, max_admin_overhead_bps=1_001),
        replace(RESTRICTED, available_from=None),
        replace(RESTRICTED, available_from=date(2026, 12, 31)),
        replace(RESTRICTED, expires_on=None),
        replace(RESTRICTED, expires_on=date(2028, 1, 1)),
    ]
    assert not [other for other in looser if RESTRICTED.may_move_into(other)]


def test_money_allowed_in_the_second_pool_was_allowed_in_the_first() -> None:
    committees = [frozenset[uuid.UUID](), frozenset({HERE}), frozenset({HERE, ELSEWHERE})]
    days = [None, JANUARY, JUNE]
    pools = [
        PoolRestrictionSpec(kind, allowed_committee_ids=allowed, expires_on=day)
        for kind, allowed, day in product(RestrictionKind, committees, days)
        if kind is not RestrictionKind.UNRESTRICTED or not (allowed or day)
    ]
    uses = [_spending(committee=committee, on=on) for committee in (HERE, ELSEWHERE, None) for on in (JANUARY, JUNE)]

    def allows(pool: PoolRestrictionSpec, use: Spending) -> bool:
        try:
            pool.require_allows(use)
        except PoolRestrictionError:
            return False
        return True

    for first, second in product(pools, pools):
        if first.may_move_into(second):
            assert all(allows(first, use) for use in uses if allows(second, use)), (first, second)

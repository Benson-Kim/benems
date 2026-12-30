"""Committee budgets from draft to payment: who may take each step, and what no step may do."""

from __future__ import annotations

import uuid
from datetime import timedelta
from functools import partial

import pytest
from django.db.models import Model, QuerySet
from django.utils import timezone

from apps.finance.domain.budget_governance import (
    BudgetHierarchyLevel,
    BudgetStatus,
    EncumbranceSourceType,
    RestrictionKind,
    VirementStatus,
    VirementTier,
)
from apps.finance.domain.enums import BudgetCategory
from apps.finance.domain.errors import (
    BudgetExceededError,
    InsufficientFundsError,
    InvalidTransitionError,
    MotionAlreadyUsedError,
    PoolRestrictionError,
)
from apps.finance.models import BudgetEncumbrance, BudgetLine, EncumbranceEvent, EventBudgetLine
from apps.finance.selectors import committee_budgets as pages
from apps.finance.services import budget_lines, ceilings, committee_budgets, encumbrances
from apps.platform.domain.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    PreconditionFailedError,
    ValidationError,
)
from apps.platform.domain.money import Currency
from apps.platform.models import AuditEvent
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.workspaces.domain.offices import GovernanceKind
from apps.workspaces.domain.quorum import MotionCategory
from apps.workspaces.domain.sharing import LinkKind
from apps.workspaces.models import CommitteeMembership
from apps.workspaces.services import collaborations, memberships
from tests.finance.budget_support import (
    ADMIN_PLAN,
    OTHER_PLAN,
    PLAN,
    Board,
    figures,
    funded,
    lines_of,
    new_board,
    safeguarding_board,
)
from tests.finance.support import REASON, Treasury, at, balance_matches, count, fresh
from tests.workspaces.support import administrator, custodians

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]


@pytest.fixture
def board(db: None) -> Board:
    return new_board()


# --- Drafting and ratifying -----------------------------------------------------------------------


def test_a_budget_takes_effect_with_the_motion_that_adopted_it(board: Board) -> None:
    budget = board.sent()
    item = board.adopted()
    budget = board.ratify(budget, item)
    assert (budget.status, budget.ratified_motion_id) == (BudgetStatus.ACTIVE, item.pk)
    assert [line.approved_minor for line in lines_of(budget)] == [1_000_000, 1_000_000]


def test_only_the_treasurer_prepares_and_only_a_chair_or_approver_ratifies(board: Board) -> None:
    budget = board.draft()
    for person in (board.chair, board.approver, board.member):
        with pytest.raises(PermissionDeniedError):
            committee_budgets.submit_budget(person, budget.pk, expected=at(2), now=timezone.now())
    board.ratify(board.sent(), by=board.approver)
    waiting = board.sent()
    for person in (board.treasurer, board.member):
        with pytest.raises(PermissionDeniedError):
            board.ratify(waiting, by=person)


def test_a_motion_authorizes_one_decision_of_any_kind(board: Board) -> None:
    item = board.adopted()
    budget = board.ratify(board.sent(), item)
    with pytest.raises(MotionAlreadyUsedError) as refused:
        board.ratify(board.sent(), item)
    assert refused.value.status_code == 409
    [source, target] = lines_of(budget)
    with pytest.raises(MotionAlreadyUsedError):
        board.agree(board.propose(source, target, 400_000), item)
    with pytest.raises(MotionAlreadyUsedError):
        board.allow_over(board.ask_over(source, 10_000), item)
    unused = board.adopted()
    listed = pages.list_unused_motions(board.chair, board.place.pk, now=timezone.now())
    assert [row.pk for row in listed] == [unused.pk]


def test_a_budget_needs_its_own_committees_adopted_finance_motion(board: Board) -> None:
    budget, other = board.sent(), new_board()
    with pytest.raises(ConflictError, match="about money"):
        board.ratify(budget, board.adopted(MotionCategory.GENERAL))
    with pytest.raises(NotFoundError):
        board.ratify(budget, other.adopted())
    with pytest.raises(PreconditionFailedError):
        committee_budgets.ratify_budget(board.chair, budget.pk, board.adopted().pk, expected=at(1), now=timezone.now())


def test_a_budget_changes_only_while_it_is_a_draft(board: Board) -> None:
    budget = board.sent()
    with pytest.raises(InvalidTransitionError):
        committee_budgets.replace_lines(
            board.treasurer, budget.pk, [PLAN], expected=at(budget.version), now=timezone.now()
        )
    back = committee_budgets.return_budget(board.approver, budget.pk, expected=at(budget.version), now=timezone.now())
    changed = committee_budgets.replace_lines(
        board.treasurer, budget.pk, [PLAN], expected=at(back.version), now=timezone.now()
    )
    assert len(lines_of(changed)) == 1
    terms = committee_budgets.BudgetTerms("Renamed", budget.starts_on, budget.ends_on, 5)
    renamed = committee_budgets.update_budget(
        board.treasurer, budget.pk, terms, expected=at(changed.version), now=timezone.now()
    )
    assert (renamed.title, renamed.minor_virement_max_minor) == ("Renamed", 5)


def test_a_budget_belongs_under_a_higher_one_and_names_what_it_is_for(board: Board, treasury: Treasury) -> None:
    master = board.draft(level=BudgetHierarchyLevel.ORGANIZATION_MASTER)
    child = board.draft(level=BudgetHierarchyLevel.EVENT, subject_id=treasury.event.pk, parent_id=master.pk)
    view = pages.get_budget(board.member, child.pk, now=timezone.now())
    assert (view.parent_title, view.summary.subject_name) == (master.title, treasury.event.name)
    with pytest.raises(ValidationError):
        board.draft(level=BudgetHierarchyLevel.COMMITTEE, parent_id=child.pk)
    with pytest.raises(ValidationError):
        board.draft(level=BudgetHierarchyLevel.EVENT, subject_id=uuid.uuid4())
    with pytest.raises(ValidationError):
        board.draft(level=BudgetHierarchyLevel.COMMITTEE, subject_id=treasury.event.pk)


# --- Promising money ------------------------------------------------------------------------------


def test_promised_money_counts_against_the_line_and_the_pool_until_it_is_let_go(board: Board) -> None:
    [line, _], pool = lines_of(board.active()), funded(500_000)
    row = board.encumber(line, pool, 400_000)
    assert figures(line) == (1_000_000, 400_000, 0)
    assert fresh(pool).encumbered_minor == 400_000
    with pytest.raises(InsufficientFundsError) as refused:
        board.encumber(line, pool, 100_001)
    assert not refused.value.details
    row = board.release(row, 150_000)
    assert (row.remaining_minor, row.released_minor) == (250_000, 150_000)
    assert figures(line)[1] == fresh(pool).encumbered_minor == 250_000
    assert count(EncumbranceEvent, encumbrance=row) == 2
    with pytest.raises(ValidationError):
        board.release(row, 250_001)


def test_a_line_never_promises_more_than_its_ceiling(board: Board) -> None:
    [line, _], pool = lines_of(board.active()), funded()
    board.encumber(line, pool, 1_000_000)
    with pytest.raises(BudgetExceededError):
        board.encumber(line, pool, 1)


def test_money_is_promised_only_under_an_active_budget_that_covers_today(board: Board) -> None:
    pool, today = funded(), timezone.localdate()
    with pytest.raises(ConflictError):
        board.encumber(lines_of(board.sent())[0], pool)
    over = board.active(starts_on=today - timedelta(days=9), ends_on=today - timedelta(days=1))
    with pytest.raises(ConflictError):
        board.encumber(lines_of(over)[0], pool)


def test_the_same_record_is_not_promised_twice(board: Board) -> None:
    [line, _], pool, source = lines_of(board.active()), funded(), uuid.uuid4()
    row = board.encumber(line, pool, source_id=source)
    with pytest.raises(ConflictError):
        board.encumber(line, pool, source_id=source)
    board.release(row, row.remaining_minor)
    board.encumber(line, pool, source_id=source)


def test_only_a_safeguarding_committee_promises_money_for_a_case(board: Board) -> None:
    with pytest.raises(ValidationError):
        board.encumber(lines_of(board.active())[0], funded(), source_type=EncumbranceSourceType.SAFEGUARDING_CASE)
    safe = safeguarding_board(custodians())
    row = safe.encumber(lines_of(safe.active())[0], funded(), source_type=EncumbranceSourceType.SAFEGUARDING_CASE)
    assert row.remaining_minor == 100_000


def test_a_committee_closes_only_once_nothing_is_reserved(board: Board) -> None:
    [line, _], pool, other = lines_of(board.active()), funded(), new_board()
    row = board.encumber(line, pool)
    with pytest.raises(ConflictError, match="money reserved"):
        board.end()
    other.end()
    board.release(row, 99_999)
    with pytest.raises(ConflictError, match="money reserved"):
        board.end()
    board.release(row, 1)
    board.end()
    with pytest.raises(ConflictError):
        board.encumber(line, pool)


def test_the_treasurer_of_a_closed_committee_still_gives_money_back(
    board: Board, monkeypatch: pytest.MonkeyPatch
) -> None:
    [line, _], pool = lines_of(board.active()), funded()
    row = board.encumber(line, pool)
    monkeypatch.setattr("apps.workspaces.services.committees.settle_before_closing", lambda caller, workspace: {})
    board.end()
    [seen] = pages.list_encumbrances(board.treasurer, line.pk, cursor=None, limit=5, now=timezone.now()).items
    assert seen.row.pk == row.pk
    assert board.release(row, row.remaining_minor).remaining_minor == 0
    assert (figures(line)[1], fresh(pool).encumbered_minor) == (0, 0)


def test_closing_a_group_whose_mandate_ended_gives_its_money_back() -> None:
    now, parent = timezone.now(), new_board()
    group = new_board(
        governance_kind=GovernanceKind.WORKING_GROUP,
        parent_workspace_id=parent.place.pk,
        mandate_valid_until=now + timedelta(days=5),
    )
    lines, pools = lines_of(group.active()), sorted((funded(), funded()), key=lambda pool: pool.pk, reverse=True)
    rows = [group.encumber(line, pool, 70_000) for line, pool in zip(lines, pools, strict=True)]
    theirs, later = parent.encumber(lines_of(parent.active())[0], pools[0], 5_000), now + timedelta(days=6)
    with pytest.raises(ConflictError, match="money reserved"):
        group.end()
    with pytest.raises((NotFoundError, PermissionDeniedError)):
        encumbrances.release(group.treasurer, rows[0].pk, amount_minor=1, reason=REASON, expected=at(1), now=later)
    group.end(now=later)
    assert [(fresh(row).remaining_minor, fresh(row).released_minor) for row in rows] == [(0, 70_000)] * 2
    assert [figures(line)[1] for line in lines] == [0, 0]
    assert [fresh(pool).encumbered_minor for pool in pools] == [5_000, 0]
    assert fresh(theirs).remaining_minor == 5_000
    [event] = _rows(AuditEvent.objects.filter(action="workspace.archive", resource_id=str(group.place.pk)))
    assert sorted(event.metadata["released_reservations"]) == sorted(str(row.pk) for row in rows)


# --- Restricted money -----------------------------------------------------------------------------


def test_restricted_money_is_used_only_as_its_conditions_allow(board: Board) -> None:
    today, other = timezone.localdate(), new_board()
    [buses, lunches] = lines_of(board.active())
    purpose = RestrictionKind.DONOR_RESTRICTED_PURPOSE
    meals = funded(kind=purpose, allowed_categories=frozenset({BudgetCategory.MEALS}))
    board.encumber(lunches, meals)
    refused = [
        (buses, meals),
        (buses, funded(kind=purpose, allowed_committee_ids=frozenset({other.place.pk}))),
        (buses, funded(kind=RestrictionKind.DONOR_RESTRICTED_TIME, available_from=today + timedelta(days=1))),
        (buses, funded(kind=RestrictionKind.DONOR_RESTRICTED_TIME, expires_on=today - timedelta(days=1))),
    ]
    for line, pool in refused:
        with pytest.raises(PoolRestrictionError):
            board.encumber(line, pool)


def test_overhead_stops_at_its_share_of_what_came_in(board: Board) -> None:
    [admin, buses] = lines_of(board.active(ADMIN_PLAN, PLAN))
    pool = funded(1_000_000, kind=RestrictionKind.BOARD_DESIGNATED, max_admin_overhead_bps=1_000)
    board.encumber(admin, pool, 100_000)
    with pytest.raises(PoolRestrictionError):
        board.encumber(admin, pool, 1)
    board.encumber(buses, pool, 900_000)


def test_a_withdrawal_cannot_free_restricted_money(treasury: Treasury) -> None:
    treasury.pool = funded(
        kind=RestrictionKind.DONOR_RESTRICTED_PURPOSE, allowed_categories=frozenset({BudgetCategory.MEALS})
    )
    with pytest.raises(PoolRestrictionError):
        treasury.execute(treasury.granted())
    assert balance_matches(treasury.pool) == 10_000_000


def test_a_withdrawal_counts_as_a_running_cost(board: Board, treasury: Treasury) -> None:
    treasury.pool = funded(1_000_000, kind=RestrictionKind.BOARD_DESIGNATED, max_admin_overhead_bps=1_000)
    [admin, _] = lines_of(board.active(ADMIN_PLAN, PLAN))
    treasury.execute(treasury.granted(60_000))
    with pytest.raises(PoolRestrictionError, match="running costs"):
        board.encumber(admin, treasury.pool, 40_001)
    board.encumber(admin, treasury.pool, 40_000)
    with pytest.raises(PoolRestrictionError, match="running costs"):
        treasury.execute(treasury.granted(1))


def test_promised_money_cannot_be_withdrawn(board: Board, treasury: Treasury) -> None:
    treasury.pool = funded(500_000)
    board.encumber(lines_of(board.active())[0], treasury.pool, 450_000)
    with pytest.raises(InsufficientFundsError):
        treasury.execute(treasury.granted(60_000))


def test_the_treasurer_chooses_among_pools_open_to_the_committee(board: Board) -> None:
    budget, other = board.active(), new_board()
    open_pool = funded()
    funded(kind=RestrictionKind.DONOR_RESTRICTED_PURPOSE, allowed_committee_ids=frozenset({other.place.pk}))
    funded(currency=Currency.USD)
    listed = pages.list_usable_pools(board.treasurer, budget.pk, now=timezone.now())
    assert [pool.pk for pool in listed] == [open_pool.pk]
    with pytest.raises(PermissionDeniedError):
        pages.list_usable_pools(board.member, budget.pk, now=timezone.now())


# --- Passing a ceiling ----------------------------------------------------------------------------


def test_overrides_together_stay_within_fifteen_percent(board: Board) -> None:
    [line, _], pool = lines_of(board.active()), funded()
    board.allow_over(board.ask_over(line, 100_000))
    second = board.ask_over(line, 50_000)
    with pytest.raises(ConflictError, match="15%"):
        board.ask_over(line, 50_001)
    board.allow_over(second, board.adopted(), by=board.approver)
    with pytest.raises(InvalidTransitionError):
        board.allow_over(second)
    board.encumber(line, pool, 1_150_000)
    assert fresh(line).variance_override_minor == 150_000


def test_whoever_asks_to_pass_a_ceiling_does_not_allow_it(board: Board) -> None:
    row = board.ask_over(lines_of(board.active())[0], 1_000)
    for person in (board.treasurer, board.member):
        with pytest.raises(PermissionDeniedError):
            board.allow_over(row, by=person)


# --- Moving money between lines -------------------------------------------------------------------


def test_a_small_move_needs_the_treasurer_and_the_chair_alone(board: Board) -> None:
    [source, target] = lines_of(board.active())
    row = board.propose(source, target, 100_000)
    assert row.tier == VirementTier.INTRA_MINOR
    with pytest.raises(PermissionDeniedError):
        board.agree(row, by=board.approver)
    with pytest.raises(ValidationError):
        board.agree(row, board.adopted())
    row = board.agree(row)
    assert row.status == VirementStatus.EXECUTED
    assert (figures(source)[0], figures(target)[0]) == (900_000, 1_100_000)
    assert fresh(source).cumulative_virement_out_minor == 100_000


def test_small_moves_cannot_add_up_to_a_large_one_without_a_motion(board: Board) -> None:
    [source, target] = lines_of(board.active())
    first, second = board.propose(source, target, 60_000), board.propose(source, target, 60_000)
    board.agree(first)
    with pytest.raises(ConflictError, match="motion"):
        board.agree(second)
    second = board.agree(second, board.adopted())
    assert (second.tier, second.status) == (VirementTier.INTRA_MAJOR, VirementStatus.EXECUTED)
    assert fresh(source).cumulative_virement_out_minor == 120_000


def test_promised_money_is_not_moved(board: Board) -> None:
    [source, target], pool = lines_of(board.active()), funded()
    row = board.propose(source, target, 90_000)
    board.encumber(source, pool, 950_000)
    with pytest.raises(BudgetExceededError):
        board.agree(row)


def test_two_committees_move_money_once_both_agree(board: Board) -> None:
    other = new_board()
    receiving = other.active(OTHER_PLAN)
    [source, _], [target] = lines_of(board.active()), lines_of(receiving)
    with pytest.raises(NotFoundError):
        board.propose(source, target, 50_000)
    link = other.share(receiving, board)
    row = board.propose(source, target, 50_000)
    assert row.tier == VirementTier.CROSS_COMMITTEE
    with pytest.raises(NotFoundError):
        pages.describe_virement(other.chair, row.pk, now=timezone.now())
    with pytest.raises(ConflictError, match="motion"):
        board.agree(row)
    row = board.agree(row, board.adopted())
    assert (row.status, figures(source)[0]) == (VirementStatus.SOURCE_APPROVED, 1_000_000)
    with pytest.raises(PermissionDeniedError):
        other.agree(row, by=other.treasurer)
    collaborations.revoke_link(other.chair, link.pk, REASON, now=timezone.now())
    with pytest.raises(ConflictError, match="no longer share"):
        other.agree(row)
    board.share(None, other, LinkKind.JOINT_CHANNEL)
    row = other.agree(row)
    assert row.status == VirementStatus.EXECUTED
    assert (figures(source)[0], figures(target)[0]) == (950_000, 1_050_000)


def test_a_committee_accepts_a_move_after_its_proposer_has_left(board: Board) -> None:
    other = new_board()
    budget = other.active(OTHER_PLAN)
    other.share(budget, board)
    [source, _], [target] = lines_of(board.active()), lines_of(budget)
    row = board.agree(board.propose(source, target, 50_000), board.adopted())
    [seat] = _rows(CommitteeMembership.objects.filter(user=board.treasurer, workspace=board.place))
    memberships.remove(administrator(), board.place.pk, seat.pk, REASON, now=timezone.now())
    assert other.agree(row).status == VirementStatus.EXECUTED


# --- Paying allocations against a ceiling ---------------------------------------------------------


def _rows[M: Model](rows: QuerySet[M]) -> list[M]:
    with rls_transaction(SYSTEM_CONTEXT):
        return list(rows)


def _bridged(board: Board, treasury: Treasury) -> tuple[BudgetLine, EventBudgetLine]:
    budget = board.active(
        committee_budgets.PlannedLine(BudgetCategory.MEALS, "Lunches", 100_000),
        level=BudgetHierarchyLevel.EVENT,
        subject_id=treasury.event.pk,
    )
    [ceiling] = lines_of(budget)
    listed = pages.list_event_ceilings(treasury.budgeter, treasury.event.pk, now=timezone.now())
    assert [view.line.pk for view in listed] == [ceiling.pk]
    line = treasury.line()
    line = budget_lines.update_line(
        treasury.budgeter,
        line.pk,
        {"governance_line_id": ceiling.pk},
        expected=at(line.version),
        now=timezone.now(),
    )
    return ceiling, line


def test_a_payment_on_an_event_counts_against_the_committees_ceiling(board: Board, treasury: Treasury) -> None:
    ceiling, line = _bridged(board, treasury)
    first, second = (treasury.approved(budget_line_id=line.pk) for _ in range(2))
    treasury.fund(200_000)
    treasury.pay(first)
    assert figures(ceiling) == (100_000, 0, 60_000)
    with pytest.raises(BudgetExceededError):
        treasury.pay(second)
    assert balance_matches(treasury.pool) == 140_000


def test_a_donors_condition_holds_for_what_is_bought_and_for_what_it_counts_as(
    board: Board, treasury: Treasury
) -> None:
    ceiling, lunches = _bridged(board, treasury)
    buses = budget_lines.create_line(
        treasury.budgeter,
        treasury.event.pk,
        category=BudgetCategory.TRAVEL,
        description="Buses",
        currency=Currency.KES,
        planned_minor=60_000,
        governance_line_id=ceiling.pk,
        now=timezone.now(),
    )
    meals, travel = (
        funded(kind=RestrictionKind.DONOR_RESTRICTED_PURPOSE, allowed_categories=frozenset({category}))
        for category in (BudgetCategory.MEALS, BudgetCategory.TRAVEL)
    )
    ride = treasury.approved(budget_line_id=buses.pk)
    for pool in (meals, travel):
        with pytest.raises(PoolRestrictionError, match="other categories"):
            treasury.pay(ride, pool=pool)
    treasury.pay(treasury.approved(budget_line_id=lunches.pk), pool=meals)
    assert figures(ceiling) == (100_000, 0, 60_000)


def test_a_line_that_restricted_money_paid_for_keeps_an_allowed_category(treasury: Treasury) -> None:
    line, unpaid = treasury.line(), treasury.line()
    allowed = frozenset({BudgetCategory.MEALS, BudgetCategory.TRAVEL})
    pool = funded(kind=RestrictionKind.DONOR_RESTRICTED_PURPOSE, allowed_categories=allowed)
    treasury.pay(treasury.approved(budget_line_id=line.pk), pool=pool)

    def recount(row: EventBudgetLine, category: BudgetCategory) -> EventBudgetLine:
        return budget_lines.update_line(
            treasury.budgeter, row.pk, {"category": category}, expected=at(fresh(row).version), now=timezone.now()
        )

    with pytest.raises(PoolRestrictionError, match="Keep its category"):
        recount(line, BudgetCategory.OTHER)
    assert recount(line, BudgetCategory.TRAVEL).category == BudgetCategory.TRAVEL
    assert recount(unpaid, BudgetCategory.OTHER).category == BudgetCategory.OTHER


def test_a_payment_uses_what_was_reserved_for_it(board: Board, treasury: Treasury) -> None:
    ceiling, line = _bridged(board, treasury)
    row = treasury.approved(budget_line_id=line.pk)
    treasury.fund(200_000)
    held = board.encumber(
        ceiling, treasury.pool, 90_000, source_type=EncumbranceSourceType.MISSION_ALLOCATION, source_id=row.pk
    )
    treasury.pay(row)
    held = fresh(held)
    assert (held.remaining_minor, held.disbursed_minor, held.released_minor) == (0, 60_000, 30_000)
    assert figures(ceiling) == (100_000, 0, 60_000)
    assert fresh(treasury.pool).encumbered_minor == 0
    assert count(BudgetEncumbrance, source_id=row.pk) == 1


def test_money_is_reserved_for_an_allocation_only_where_paying_it_finds_the_money(
    board: Board, treasury: Treasury
) -> None:
    ceiling, line = _bridged(board, treasury)
    treasury.fund(500_000)
    elsewhere, charged = treasury.approved(), treasury.approved(budget_line_id=line.pk)
    reserve = partial(board.encumber, ceiling, treasury.pool, 10_000)
    for allocation_id in (None, uuid.uuid4(), elsewhere.pk):
        with pytest.raises(ValidationError, match="unpaid allocation"):
            reserve(source_type=EncumbranceSourceType.MISSION_ALLOCATION, source_id=allocation_id)
    treasury.pay(charged)
    with pytest.raises(ValidationError, match="unpaid allocation"):
        reserve(source_type=EncumbranceSourceType.MISSION_ALLOCATION, source_id=charged.pk)
    assert reserve(source_id=None).source_id is not None


def test_the_trail_of_a_payment_names_the_line_and_the_money_it_used(board: Board, treasury: Treasury) -> None:
    ceiling, line = _bridged(board, treasury)
    treasury.fund(200_000)
    charged, plain = treasury.approved(budget_line_id=line.pk), treasury.approved()
    treasury.pay(charged)
    treasury.pay(plain)
    [used] = _rows(BudgetEncumbrance.objects.filter(source_id=charged.pk))
    [event] = _rows(AuditEvent.objects.filter(action="finance.allocation.disburse", resource_id=str(charged.pk)))
    assert (event.metadata["line_id"], event.metadata["encumbrance_id"]) == (str(ceiling.pk), str(used.pk))
    [event] = _rows(AuditEvent.objects.filter(action="finance.allocation.disburse", resource_id=str(plain.pk)))
    assert not {"line_id", "encumbrance_id"} & event.metadata.keys()


def test_the_trail_holds_no_words_that_people_typed(board: Board) -> None:
    typed = "Words only the committee reads"
    plan = committee_budgets.PlannedLine(BudgetCategory.TRAVEL, typed, 1_000_000)
    [line, _] = lines_of(board.active(plan, OTHER_PLAN, title=typed))
    pool, now = funded(), timezone.now()
    row = board.encumber(line, pool, description=typed)
    encumbrances.release(
        board.treasurer, row.pk, amount_minor=1, reason=typed, expected=at(fresh(row).version), now=now
    )
    ceilings.request_override(board.treasurer, line.pk, amount_minor=1_000, reason=typed, now=now)
    ceilings.propose_virement(
        board.treasurer,
        source_line_id=line.pk,
        target_line_id=lines_of(line.budget)[1].pk,
        amount_minor=1_000,
        reason=typed,
        now=now,
    )
    events = _rows(AuditEvent.objects.filter(metadata__workspace_id=str(board.place.pk), action__startswith="finance."))
    assert len({event.action for event in events}) >= 6
    assert not [event.action for event in events if typed in str(event.metadata)]


def test_an_event_never_counts_against_a_safeguarding_committee(treasury: Treasury) -> None:
    safe = safeguarding_board(custodians())
    [ceiling, _] = lines_of(safe.active(level=BudgetHierarchyLevel.EVENT, subject_id=treasury.event.pk))
    assert pages.list_event_ceilings(treasury.budgeter, treasury.event.pk, now=timezone.now()) == []
    line = treasury.line()
    with pytest.raises(ValidationError, match="active committee budget"):
        budget_lines.update_line(
            treasury.budgeter,
            line.pk,
            {"governance_line_id": ceiling.pk},
            expected=at(line.version),
            now=timezone.now(),
        )


def test_a_shared_budget_closes_when_the_sharing_ends(board: Board) -> None:
    second, budget = new_board(), board.active()
    board.share(budget, second)
    assert pages.get_budget(second.member, budget.pk, now=timezone.now()).summary.is_shared
    later = timezone.now() + timedelta(days=31)
    with pytest.raises(NotFoundError):
        pages.get_budget(second.member, budget.pk, now=later)
    assert not pages.list_budgets(second.member, workspace_id=None, status=None, cursor=None, limit=5, now=later).items


def test_an_allocation_is_not_paid_past_what_is_reserved_for_it_elsewhere(board: Board, treasury: Treasury) -> None:
    ceiling, line = _bridged(board, treasury)
    row, other = treasury.approved(budget_line_id=line.pk), funded()
    held = board.encumber(
        ceiling, other, 60_000, source_type=EncumbranceSourceType.MISSION_ALLOCATION, source_id=row.pk
    )
    treasury.fund(200_000)
    with pytest.raises(ConflictError, match="another pool"):
        treasury.pay(row)
    budget_lines.update_line(
        treasury.budgeter,
        line.pk,
        {"governance_line_id": None},
        expected=at(fresh(line).version),
        now=timezone.now(),
    )
    with pytest.raises(ConflictError, match="another line"):
        treasury.pay(row, pool=other)
    board.release(held, 60_000)
    treasury.pay(row)
    assert (figures(ceiling), balance_matches(treasury.pool)) == ((100_000, 0, 0), 140_000)


def test_an_event_line_counts_only_against_a_budget_for_its_event(board: Board, treasury: Treasury) -> None:
    [elsewhere, _] = lines_of(board.active())
    line = treasury.line()
    with pytest.raises(ValidationError):
        budget_lines.update_line(
            treasury.budgeter,
            line.pk,
            {"governance_line_id": elsewhere.pk},
            expected=at(line.version),
            now=timezone.now(),
        )

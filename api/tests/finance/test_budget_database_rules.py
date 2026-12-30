"""The database's own rules for committee budgets, checked as the role the application connects with."""

from __future__ import annotations

import itertools
import uuid
from collections.abc import Callable
from datetime import timedelta
from functools import partial

import pytest
from django.db import DatabaseError, connection, transaction
from django.db.models import Model
from django.utils import timezone

from apps.finance.db import budget_rules
from apps.finance.domain.budget_governance import BudgetHierarchyLevel, PoolRestrictionSpec, RestrictionKind
from apps.finance.domain.enums import BudgetCategory
from apps.finance.models import (
    Budget,
    BudgetEncumbrance,
    BudgetLine,
    BudgetVarianceOverrideApproval,
    BudgetVirement,
    EncumbranceEvent,
    EventBudgetLine,
    FundPool,
)
from apps.finance.services import budget_lines
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.platform.domain.money import Currency
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.workspaces.domain.sharing import AccessMode, LinkKind, PinnableType
from apps.workspaces.models import WorkspaceResourcePin
from apps.workspaces.services import collaborations
from tests.conftest import as_probe, context_of
from tests.finance.budget_support import ADMIN_PLAN, OTHER_PLAN, Board, funded, lines_of, new_board, safeguarding_board
from tests.finance.support import REASON, Treasury, across, fresh
from tests.people import new_account
from tests.workspaces.support import current, custodians, motion, refused_by_database

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.security_authz,
    pytest.mark.production_database,
    pytest.mark.usefixtures("probe_role"),
]
FIGURES: tuple[type[Model], ...] = (Budget, BudgetLine)
INNER: tuple[type[Model], ...] = (BudgetEncumbrance, EncumbranceEvent, BudgetVarianceOverrideApproval, BudgetVirement)


@pytest.fixture
def board(db: None) -> Board:
    return new_board()


def _counts(person: AppUser, models: tuple[type[Model], ...] = (*FIGURES, *INNER)) -> list[int]:
    with as_probe(context_of(person)):
        return [model._default_manager.count() for model in models]


def _as(person: AppUser, statement: Callable[[], object], words: str) -> None:
    """Straight at the table, past every service, with the rights the server writes with in that person's name."""
    with as_probe(context_of(person).as_system()):
        refused_by_database(statement, words)


def _code(statement: Callable[[], object], words: str = "") -> str | None:
    """A person without the right to write gets the same code as a broken rule, so ``words`` tells them apart."""
    with pytest.raises(DatabaseError, match=words) as refused, transaction.atomic():
        statement()
    return getattr(refused.value.__cause__, "sqlstate", None)


# --- Who reads what -------------------------------------------------------------------------------


def _pin_a_motion(board: Board, guest: AppUser) -> WorkspaceResourcePin:
    given = collaborations.pin_for_guest(
        board.chair,
        board.place.pk,
        guest_id=guest.pk,
        resource_type=PinnableType.COMMITTEE_MOTION,
        resource_id=motion(board.member, board.place).pk,
        access_mode=AccessMode.READ,
        days=5,
        now=timezone.now(),
    )
    return given.pin


def _busy(board: Board) -> Budget:
    budget = board.active()
    [line, other] = lines_of(budget)
    board.encumber(line, funded())
    board.ask_over(line, 1_000)
    board.propose(line, other, 1_000)
    return budget


def test_a_shared_budget_goes_one_step_and_no_further(board: Board) -> None:
    second, third = new_board(), new_board()
    budget = _busy(board)
    board.share(budget, second)
    second.share(None, third, kind=LinkKind.JOINT_CHANNEL)
    guest = new_account()
    _pin_a_motion(third, guest)
    assert _counts(board.member) == [1, 2, 1, 1, 1, 1]
    assert _counts(second.member) == [1, 2, 0, 0, 0, 0]
    assert _counts(third.member) == [0] * 6
    assert _counts(current(guest)) == [0] * 6
    with rls_transaction(SYSTEM_CONTEXT):
        assert not Budget.objects.filter(workspace=second.place).exists()


def test_a_committee_cannot_pass_on_a_budget_it_was_shown(board: Board) -> None:
    second, third = new_board(), new_board()
    budget = board.active()
    board.share(budget, second)
    with pytest.raises(Exception, match=r"committee|not found|own"):
        second.share(budget, third)
    assert _counts(third.member) == [0] * 6


def test_a_share_that_ends_closes_the_budget(board: Board) -> None:
    second = new_board()
    link = board.share(board.active(), second)
    assert _counts(second.member, FIGURES) == [1, 2]
    collaborations.revoke_link(board.chair, link.pk, REASON, now=timezone.now())
    assert _counts(second.member, FIGURES) == [0, 0]


def test_keepers_of_the_funds_see_budgets_but_not_those_of_safeguarding(board: Board) -> None:
    keeper = across(Role.LEADERSHIP_COORDINATOR)
    _busy(board)
    before = _counts(keeper)
    assert before == [1, 2, 1, 1, 1, 1]
    safe = safeguarding_board(custodians())
    _busy(safe)
    assert _counts(keeper) == before
    assert _counts(safe.member) == [1, 2, 1, 1, 1, 1]
    assert _counts(across(Role.CONTENT_EDITOR)) == [0] * 6


def test_budgets_and_grants_are_never_pinned_for_a_guest(board: Board) -> None:
    budget, pin = board.active(), _pin_a_motion(board, new_account())
    refusals = {"finance_budget": "workspaces_pin_known_type", "finance_donor_grant": "shows only its own records"}
    for kind, words in refusals.items():
        forged = WorkspaceResourcePin(
            workspace=board.place,
            grant_id=pin.grant_id,
            resource_type=kind,
            resource_id=budget.pk,
            pinned_by=board.chair,
            created_at=pin.created_at,
            expires_at=pin.expires_at,
        )
        with rls_transaction(SYSTEM_CONTEXT):
            refused_by_database(partial(forged.save, force_insert=True), words)


def test_the_store_knows_whose_budget_it_is_and_shares_no_grant_yet(board: Board) -> None:
    budget, other = board.active(), new_board()
    with rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
        cursor.execute(
            "SELECT workspaces_owns_resource(%s, 'finance_budget', %s),"
            " workspaces_owns_resource(%s, 'finance_budget', %s),"
            " workspaces_owns_resource(%s, 'finance_donor_grant', %s)",
            [board.place.pk, budget.pk, other.place.pk, budget.pk, board.place.pk, budget.pk],
        )
        assert cursor.fetchone() == (True, False, False)


# --- What no writer can do ------------------------------------------------------------------------


def test_people_only_read_whatever_their_office(board: Board) -> None:
    budget = board.active()
    line, pool = lines_of(budget)[0], funded()
    for person in (board.treasurer, board.chair):
        with as_probe(context_of(person)):
            assert BudgetLine.objects.filter(pk=line.pk).exists()
            assert BudgetLine.objects.filter(pk=line.pk).update(approved_minor=2_000_000, version=2) == 0
            assert Budget.objects.filter(pk=budget.pk).update(title="Mine", version=budget.version + 1) == 0
            mine = _encumbrance(board, line, pool)
            mine.created_by = person
            assert _code(partial(mine.save, force_insert=True), "row-level") == "42501"


def test_a_line_never_holds_more_than_its_ceiling(board: Board) -> None:
    line = lines_of(board.active())[0]
    _as(
        board.treasurer,
        lambda: BudgetLine.objects.filter(pk=line.pk).update(encumbered_minor=1_000_001, version=line.version + 1),
        "finance_budgetline_within_ceiling",
    )


def test_totals_that_no_encumbrance_explains_are_refused(board: Board) -> None:
    line, pool = lines_of(board.active())[0], funded()

    def reserve_nothing() -> None:
        BudgetLine.objects.filter(pk=line.pk).update(encumbered_minor=5, version=line.version + 1)
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    _as(board.treasurer, reserve_nothing, "what their encumbrances add up to")
    with rls_transaction(SYSTEM_CONTEXT):

        def promise_from_the_pool() -> None:
            FundPool.objects.filter(pk=pool.pk).update(encumbered_minor=5, version=fresh(pool).version + 1)
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

        refused_by_database(promise_from_the_pool, "what their encumbrances add up to")


def test_a_ceiling_changes_only_with_a_decision(board: Board) -> None:
    line = lines_of(board.active())[0]

    def raise_it() -> None:
        BudgetLine.objects.filter(pk=line.pk).update(approved_minor=2_000_000, version=line.version + 1)
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    _as(board.treasurer, raise_it, "a ceiling is what was approved")


def _encumbrance(board: Board, line: BudgetLine, pool: FundPool) -> BudgetEncumbrance:
    now = timezone.now()
    return BudgetEncumbrance(
        budget_line=line,
        fund_pool=pool,
        currency=line.currency,
        source_type="PURCHASE_COMMITMENT",
        source_id=uuid.uuid4(),
        description="Straight at the table",
        original_minor=10,
        remaining_minor=10,
        created_by=board.treasurer,
        created_at=now,
        updated_at=now,
    )


def test_restricted_money_is_refused_with_the_code_for_no_right(board: Board) -> None:
    line = lines_of(board.active())[0]
    elsewhere = funded(
        kind=RestrictionKind.DONOR_RESTRICTED_PURPOSE, allowed_categories=frozenset({BudgetCategory.MEALS})
    )
    with as_probe(context_of(board.treasurer).as_system()):
        assert _code(lambda: _encumbrance(board, line, elsewhere).save(force_insert=True), "other kinds") == "42501"


def test_an_event_line_never_names_a_safeguarding_committees_budget(treasury: Treasury) -> None:
    safe, line = safeguarding_board(custodians()), treasury.line()
    [ceiling, _] = lines_of(safe.active(level=BudgetHierarchyLevel.EVENT, subject_id=treasury.event.pk))
    _as(
        treasury.budgeter,
        lambda: EventBudgetLine.objects.filter(pk=line.pk).update(governance_line=ceiling, version=2),
        "active budget of its own event",
    )


def test_the_ledger_asks_what_was_bought_and_not_only_what_it_counts_as(
    board: Board, treasury: Treasury, monkeypatch: pytest.MonkeyPatch
) -> None:
    [ceiling] = lines_of(board.active(OTHER_PLAN, level=BudgetHierarchyLevel.EVENT, subject_id=treasury.event.pk))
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
    meals = funded(kind=RestrictionKind.DONOR_RESTRICTED_PURPOSE, allowed_categories=frozenset({BudgetCategory.MEALS}))
    ride = treasury.approved(budget_line_id=buses.pk)
    monkeypatch.setattr(PoolRestrictionSpec, "require_allows", lambda self, use: None)
    assert _code(lambda: treasury.pay(ride, pool=meals), "other kinds of cost") == "42501"


def test_what_restricted_money_paid_for_stays_a_kind_of_cost_it_allows(treasury: Treasury) -> None:
    line = treasury.line()
    pool = funded(kind=RestrictionKind.DONOR_RESTRICTED_PURPOSE, allowed_categories=frozenset({BudgetCategory.MEALS}))
    treasury.pay(treasury.approved(budget_line_id=line.pk), pool=pool)
    row = fresh(line)
    with as_probe(context_of(treasury.budgeter)):
        rows = EventBudgetLine.objects.filter(pk=line.pk)
        change = partial(rows.update, category=BudgetCategory.OTHER.value, version=row.version + 1)
        assert _code(change, "a kind of cost it allows") == "42501"


def test_running_costs_stop_at_their_share_of_the_pool(board: Board) -> None:
    line = lines_of(board.active(ADMIN_PLAN))[0]
    pool = funded(80, kind=RestrictionKind.BOARD_DESIGNATED, max_admin_overhead_bps=1_000)
    with as_probe(context_of(board.treasurer).as_system()):
        assert _code(lambda: _encumbrance(board, line, pool).save(force_insert=True), "overhead") == "42501"


def test_a_withdrawal_stops_at_the_share_for_running_costs(treasury: Treasury, monkeypatch: pytest.MonkeyPatch) -> None:
    treasury.pool = funded(100_000, kind=RestrictionKind.BOARD_DESIGNATED, max_admin_overhead_bps=1_000)
    within, over = treasury.granted(10_000), treasury.granted(1)
    monkeypatch.setattr("apps.finance.services.withdrawals.require_allowed", lambda *args, **kwargs: None)
    treasury.execute(within)
    assert _code(lambda: treasury.execute(over), "overhead") == "42501"


def test_a_pool_without_restrictions_has_no_conditions(board: Board) -> None:
    pool = funded(kind=RestrictionKind.BOARD_DESIGNATED, max_admin_overhead_bps=1_000)
    pool.pk, pool.code, pool.balance_minor = uuid.uuid4(), "OPEN-WITH-LIMITS", 0
    pool.version, pool.restriction_kind = 1, RestrictionKind.UNRESTRICTED.value
    with rls_transaction(context_of(pool.created_by).as_system()):
        refused_by_database(lambda: pool.save(force_insert=True), "finance_pool_known_restriction")


def test_what_was_given_back_stays_given_back(board: Board) -> None:
    row = board.release(board.encumber(lines_of(board.active())[0], funded()), 40_000)
    _as(
        board.treasurer,
        lambda: BudgetEncumbrance.objects.filter(pk=row.pk).update(
            released_minor=0, remaining_minor=row.original_minor, version=row.version + 1
        ),
        "stays so",
    )


def test_no_budget_or_decision_is_deleted(board: Board) -> None:
    budget = _busy(board)
    with rls_transaction(SYSTEM_CONTEXT):
        rows = [
            Budget.objects.filter(pk=budget.pk),
            BudgetVarianceOverrideApproval.objects.filter(budget_line__budget=budget),
            BudgetVirement.objects.filter(source_line__budget=budget),
        ]
        for found in rows:
            assert found.exists()
            refused_by_database(partial(found._raw_delete, using=found.db), "never|kept|delete")


def test_the_conditions_of_a_pool_are_there_for_good(board: Board) -> None:
    pool = funded(kind=RestrictionKind.BOARD_DESIGNATED, max_admin_overhead_bps=1_000)
    with rls_transaction(SYSTEM_CONTEXT):
        refused_by_database(
            lambda: FundPool.objects.filter(pk=pool.pk).update(max_admin_overhead_bps=None, version=pool.version + 1),
            "fixed|never change|restriction",
        )


def test_the_database_compares_pools_as_the_rules_do(board: Board) -> None:
    today, other = timezone.localdate(), new_board()
    committees = frozenset({board.place.pk, other.place.pk})
    purpose, time = RestrictionKind.DONOR_RESTRICTED_PURPOSE, RestrictionKind.DONOR_RESTRICTED_TIME
    pools = [
        funded(),
        funded(kind=RestrictionKind.BOARD_DESIGNATED),
        funded(kind=RestrictionKind.BOARD_DESIGNATED, max_admin_overhead_bps=1_000),
        funded(kind=purpose, allowed_committee_ids=committees),
        funded(kind=purpose, allowed_committee_ids=frozenset({board.place.pk}), max_admin_overhead_bps=500),
        funded(kind=purpose, allowed_categories=frozenset({BudgetCategory.MEALS})),
        funded(kind=time, available_from=today),
        funded(kind=time, available_from=today + timedelta(days=1), expires_on=today + timedelta(days=9)),
        funded(kind=time, expires_on=today + timedelta(days=30)),
    ]
    answers = {True: 0, False: 0}
    with rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
        for source, dest in itertools.product(pools, repeat=2):
            allowed = source.restriction.may_move_into(dest.restriction)
            move = partial(cursor.execute, "SELECT finance_require_restrictions_kept(%s, %s)", [source.pk, dest.pk])
            if allowed:
                move()
            else:
                assert _code(move, "looser conditions") == "42501", (source.restriction, dest.restriction)
            answers[allowed] += 1
    assert min(answers.values()) > 20


def test_what_happened_to_an_encumbrance_is_never_rewritten(board: Board) -> None:
    row = board.encumber(lines_of(board.active())[0], funded())
    with rls_transaction(SYSTEM_CONTEXT):
        events = EncumbranceEvent.objects.filter(encumbrance=row)
        refused_by_database(lambda: events.update(amount_minor=1), "never|append|kept")
        refused_by_database(lambda: events.delete(), "never|append|kept")
        refused_by_database(lambda: BudgetEncumbrance.objects.filter(pk=row.pk).delete(), "never|kept|delete")


def test_one_motion_serves_one_decision_in_any_table(board: Board) -> None:
    item = board.adopted()
    budget = board.ratify(board.sent(), item)
    row = board.ask_over(lines_of(budget)[0], 1_000)
    now = timezone.now()

    def allow_with_the_same_motion() -> None:
        BudgetVarianceOverrideApproval.objects.filter(pk=row.pk).update(
            status="APPROVED", approved_by=board.chair, approved_at=now, ratified_motion=item, version=2, updated_at=now
        )

    with as_probe(context_of(board.chair).as_system()):
        assert _code(allow_with_the_same_motion, "one decision") == "23505"


def test_nobody_ratifies_without_an_adopted_motion_about_money(board: Board) -> None:
    budget, now = board.sent(), timezone.now()
    undecided = motion(board.member, board.place)
    _as(
        board.chair,
        lambda: Budget.objects.filter(pk=budget.pk).update(
            status="ACTIVE",
            ratified_by=board.chair,
            ratified_at=now,
            ratified_motion=undecided,
            version=budget.version + 1,
            updated_at=now,
        ),
        "rests on a finance motion",
    )


def test_a_large_move_is_refused_without_a_motion(board: Board) -> None:
    [source, target] = lines_of(board.active())
    row, now = board.propose(source, target, 400_000), timezone.now()
    _as(
        board.chair,
        lambda: BudgetVirement.objects.filter(pk=row.pk).update(
            status="EXECUTED", approved_by=board.chair, approved_at=now, executed_at=now, version=2, updated_at=now
        ),
        "motion|finance_virement",
    )


def test_a_move_called_small_is_measured_again(board: Board) -> None:
    [source, target] = lines_of(board.active())
    row, now = board.propose(source, target, 90_000), timezone.now()
    board.agree(board.propose(source, target, 20_000))
    _as(
        board.chair,
        lambda: BudgetVirement.objects.filter(pk=row.pk).update(
            status="EXECUTED", approved_by=board.chair, approved_at=now, executed_at=now, version=2, updated_at=now
        ),
        "a larger move needs a motion",
    )


def test_a_line_never_passes_its_ceiling_by_more_than_fifteen_percent(board: Board) -> None:
    line = lines_of(board.active())[0]
    _as(
        board.chair,
        lambda: BudgetLine.objects.filter(pk=line.pk).update(variance_override_minor=150_001, version=line.version + 1),
        "finance_budgetline_overrides_within_limit",
    )


def test_a_move_between_committees_needs_the_other_ones_chair(board: Board) -> None:
    other = new_board()
    receiving = other.active(OTHER_PLAN)
    link = other.share(receiving, board)
    row = board.propose(lines_of(board.active())[0], lines_of(receiving)[0], 1_000)
    row, now = board.agree(row, board.adopted()), timezone.now()
    for person in (other.treasurer, other.approver):
        _as(
            person,
            partial(
                BudgetVirement.objects.filter(pk=row.pk).update,
                status="EXECUTED",
                accepted_by=person,
                accepted_at=now,
                executed_at=now,
                collaboration_link=link,
                version=row.version + 1,
                updated_at=now,
            ),
            "the chair of the committee that receives",
        )


def test_the_active_reservations_have_their_own_covering_indexes() -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT indexname, indexdef FROM pg_indexes WHERE indexname LIKE 'idx_finance_encumbrance_active_%%'"
            " ORDER BY indexname"
        )
        found = dict(cursor.fetchall())
        cursor.execute(
            "SELECT relname, reloptions FROM pg_class WHERE relname IN"
            " ('finance_fundpool', 'finance_budgetline', 'finance_budgetencumbrance')"
        )
        storage = {name: set(options or ()) for name, options in cursor.fetchall()}
    assert set(found) == {"idx_finance_encumbrance_active_line", "idx_finance_encumbrance_active_pool"}
    assert all("INCLUDE" in text and "WHERE (remaining_minor > 0)" in text for text in found.values())
    assert all("fillfactor=85" in options for options in storage.values())
    assert "autovacuum_vacuum_scale_factor=0.02" in storage["finance_fundpool"]


def test_the_rules_come_off_and_go_back_on() -> None:
    with connection.cursor() as cursor:
        for statements in (budget_rules.REVERSE_SQL, budget_rules.FORWARD_SQL):
            for statement in [statements] if isinstance(statements, str) else statements:
                cursor.execute(statement)

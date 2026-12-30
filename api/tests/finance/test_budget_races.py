"""What must hold when people commit and move the same committee's money at the same moment."""

from __future__ import annotations

import threading
from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from functools import partial

import pytest
from django.db import connection

from apps.finance.domain.budget_governance import VirementStatus
from apps.finance.models import BudgetEncumbrance, BudgetVirement
from apps.platform.services.audit import verify_audit_chain
from tests.finance.budget_support import OTHER_PLAN, Board, figures, funded, lines_of, new_board
from tests.finance.support import balance_matches, count, fresh
from tests.workspaces.support import administrator

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_race,
    pytest.mark.django_db(transaction=True),
    pytest.mark.usefixtures("production_database"),
]


def _at_once(tasks: Sequence[Callable[[], object]]) -> Counter[str]:
    """One connection for each task, all released together. A deadlock shows as the database's own error."""
    barrier = threading.Barrier(len(tasks))

    def work(task: Callable[[], object]) -> str:
        try:
            connection.ensure_connection()
            barrier.wait(timeout=60)
            task()
        except Exception as error:
            return type(error).__name__
        else:
            return "ok"
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=len(tasks)) as workers:
        return Counter(workers.map(work, tasks))


@pytest.fixture
def board(transactional_db: None) -> Board:
    return new_board()


def test_twenty_commitments_never_pass_the_line(board: Board) -> None:
    [line, _], pool = lines_of(board.active()), funded()
    outcomes = _at_once([partial(board.encumber, line, pool, 150_000)] * 20)
    assert outcomes == {"ok": 6, "BudgetExceededError": 14}
    assert figures(line) == (1_000_000, 900_000, 0)
    assert fresh(pool).encumbered_minor == 900_000
    assert count(BudgetEncumbrance, budget_line=line) == 6
    assert verify_audit_chain()[1] is None


def test_twenty_commitments_never_overdraw_the_pool(board: Board) -> None:
    [first, second], pool = lines_of(board.active()), funded(500_000)
    outcomes = _at_once([partial(board.encumber, line, pool, 60_000) for line in (first, second) * 10])
    assert outcomes == {"ok": 8, "InsufficientFundsError": 12}
    assert fresh(pool).encumbered_minor == 480_000 == figures(first)[1] + figures(second)[1]
    assert balance_matches(pool) == 500_000


def test_moves_in_both_directions_wait_for_each_other(board: Board) -> None:
    other = new_board()
    ours, theirs = board.active(), other.active(OTHER_PLAN)
    [ours_line, _], [their_line] = lines_of(ours), lines_of(theirs)
    board.share(ours, other)
    other.share(theirs, board)
    pairs = 5
    going = [board.agree(board.propose(ours_line, their_line, 30_000), board.adopted()) for _ in range(pairs)]
    coming = [other.agree(other.propose(their_line, ours_line, 20_000), other.adopted()) for _ in range(pairs)]
    outcomes = _at_once([partial(other.agree, row) for row in going] + [partial(board.agree, row) for row in coming])
    assert outcomes == {"ok": pairs * 2}
    assert count(BudgetVirement, status=VirementStatus.EXECUTED.value) == pairs * 2
    assert (figures(ours_line)[0], figures(their_line)[0]) == (950_000, 1_050_000)


def test_one_motion_ratifies_one_of_two_budgets(board: Board) -> None:
    item, budgets = board.adopted(), [board.sent(), board.sent()]
    outcomes = _at_once([partial(board.ratify, budget, item) for budget in budgets])
    assert outcomes == {"ok": 1, "MotionAlreadyUsedError": 1}


def test_one_motion_serves_one_of_a_budget_a_move_and_a_ceiling(board: Board) -> None:
    [source, target], item = lines_of(board.active()), board.adopted()
    outcomes = _at_once(
        [
            partial(board.ratify, board.sent(), item),
            partial(board.agree, board.propose(source, target, 400_000), item),
            partial(board.allow_over, board.ask_over(target, 10_000), item),
        ]
    )
    assert outcomes == {"ok": 1, "MotionAlreadyUsedError": 2}


def test_a_committee_never_closes_over_money_being_reserved(board: Board) -> None:
    [line, _], pool = lines_of(board.active()), funded()
    outcomes = _at_once([partial(board.end, administrator())] + [partial(board.encumber, line, pool, 10_000)] * 9)
    is_closed, held = fresh(board.place).archived_at is not None, fresh(pool).encumbered_minor
    assert (is_closed, held) in {(True, 0), (False, 90_000)}
    assert outcomes == ({"ok": 1, "ConflictError": 9} if is_closed else {"ok": 9, "ConflictError": 1})


def test_commitments_and_releases_together_leave_true_totals(board: Board) -> None:
    [line, _], pool = lines_of(board.active()), funded()
    held = [board.encumber(line, pool, 40_000) for _ in range(10)]
    outcomes = _at_once(
        [partial(board.release, row, 40_000) for row in held] + [partial(board.encumber, line, pool, 10_000)] * 10
    )
    assert outcomes == {"ok": 20}
    assert figures(line)[1] == fresh(pool).encumbered_minor == 100_000

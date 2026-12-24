"""Rules that must hold when requests arrive together. Every worker has its own connection and starts at the
same barrier."""

from __future__ import annotations

from functools import partial

import pytest
from django.test import Client

from apps.finance.domain.allocations import AllocationStep
from apps.finance.models import EventBudgetLine, FundMovement, FundPool, MissionAllocation
from apps.finance.selectors import pools as pool_reads
from apps.finance.services import allocations
from apps.finance.services.locks import lock_finance
from apps.missions.domain.programme import EventPhase
from apps.missions.services import events
from apps.platform.services.audit import verify_audit_chain
from tests.conftest import sign_in
from tests.programme import (
    as_person,
    funded_mission,
    make_draft,
    make_line,
    make_pool,
    match,
    run_together,
    step,
    while_held,
)

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_race,
    pytest.mark.django_db(transaction=True),
    pytest.mark.usefixtures("production_database"),
]


def _adds_up(pool: FundPool) -> None:
    pool.refresh_from_db()
    assert pool_reads.ledger_totals(pool.pk).matches(pool)
    lines = EventBudgetLine.objects.filter(fund_pool=pool)
    assert sum(line.reserved_minor for line in lines) == pool.reserved_minor
    assert sum(line.spent_minor for line in lines) == pool.spent_minor
    assert pool.reserved_minor + pool.spent_minor <= pool.pool_balance_minor


def test_reservations_made_together_never_overdraw_the_pool() -> None:
    m = funded_mission(balance=100_000)
    lines = [m.line, make_line(m.admin, m.mission.pk, m.pool)]
    drafts = [make_draft(m.first, lines[index % 2], 30_000) for index in range(8)]
    outcomes = run_together([partial(step, m.second, draft, AllocationStep.APPROVE) for draft in drafts])
    assert sorted(outcomes) == ["ConflictError"] * 5 + ["ok"] * 3
    m.pool.refresh_from_db()
    assert m.pool.reserved_minor == 90_000
    _adds_up(m.pool)
    assert MissionAllocation.objects.filter(status="APPROVED").count() == 3
    assert verify_audit_chain()[1] is None


def test_one_allocation_approved_by_two_people_at_once_reserves_once() -> None:
    m = funded_mission()
    draft = make_draft(m.first, m.line)
    people = [m.second, m.admin]
    outcomes = run_together([partial(step, person, draft, AllocationStep.APPROVE) for person in people])
    assert sorted(outcomes) == ["PreconditionFailedError", "ok"]
    assert FundMovement.objects.filter(allocation=draft).count() == 1
    _adds_up(m.pool)


def test_an_edit_and_an_approval_at_once_never_approve_a_contributor() -> None:
    m = funded_mission()
    for _ in range(5):
        draft = make_draft(m.first, m.line, 1_000)

        def edit(draft: MissionAllocation = draft) -> None:
            with as_person(m.second):
                allocations.edit_allocation(m.second, draft.pk, {"amount_minor": 2_000}, match(1))

        outcomes = run_together([edit, partial(step, m.second, draft, AllocationStep.APPROVE)])
        assert sorted(outcomes) == ["PreconditionFailedError", "ok"]
        draft.refresh_from_db()
        assert draft.approved_by_id not in draft.contributor_user_ids
    _adds_up(m.pool)


def test_transactions_that_name_rows_in_opposite_order_do_not_deadlock() -> None:
    m = funded_mission()
    second_pool = make_pool(m.admin)
    second_line = make_line(m.admin, m.mission.pk, second_pool)
    here, there = make_draft(m.first, m.line, 100), make_draft(m.first, second_line, 100)
    names = [
        ([m.pool.pk, second_pool.pk], [m.line.pk, second_line.pk], [here.pk, there.pk]),
        ([second_pool.pk, m.pool.pk], [second_line.pk, m.line.pk], [there.pk, here.pk]),
    ]

    def hold(index: int) -> None:
        pool_ids, line_ids, allocation_ids = names[index % 2]
        for _ in range(10):
            with as_person(m.admin):
                lock_finance(m.admin, pools=pool_ids, lines=line_ids, allocations=allocation_ids)

    assert run_together([partial(hold, index) for index in range(4)]) == ["ok"] * 4


def test_allocations_swapping_lines_at_once_both_succeed() -> None:
    m = funded_mission()
    second_line = make_line(m.admin, m.mission.pk, make_pool(m.admin))
    here, there = make_draft(m.first, m.line, 100), make_draft(m.first, second_line, 100)

    def move(allocation: MissionAllocation, line: EventBudgetLine) -> None:
        with as_person(m.second):
            allocations.edit_allocation(m.second, allocation.pk, {"budget_line_id": line.pk}, match(1))

    assert run_together([partial(move, here, second_line), partial(move, there, m.line)]) == ["ok", "ok"]


def test_an_approval_waits_for_its_event_being_cancelled_and_is_then_refused() -> None:
    m = funded_mission()
    draft = make_draft(m.first, m.line)

    def cancel() -> None:
        with as_person(m.admin):
            events.update_event(m.admin, m.mission.pk, {"phase": EventPhase.CANCELLED}, match(1))

    assert while_held(cancel, partial(step, m.second, draft, AllocationStep.APPROVE)) == "ConflictError"
    _adds_up(m.pool)


def test_a_payment_retried_at_the_same_moment_happens_once() -> None:
    m = funded_mission()
    approved = step(m.second, make_draft(m.first, m.line), AllocationStep.APPROVE)
    clients = [sign_in(m.second) for _ in range(3)]
    answers: list[tuple[int, object]] = []

    def pay(client: Client) -> None:
        response = client.post(
            f"/api/v1/allocations/{approved.pk}/pay",
            {},
            content_type="application/json",
            headers={"Idempotency-Key": "one-payment", "If-Match": '"2"'},
        )
        answers.append((response.status_code, response.json()["status"]))

    assert run_together([partial(pay, client) for client in clients]) == ["ok"] * 3
    assert answers == [(200, "PAID")] * 3
    assert list(FundMovement.objects.filter(allocation=approved).values_list("kind", flat=True).order_by("kind")) == [
        "RESERVE",
        "SPEND",
    ]
    _adds_up(m.pool)


def test_a_payment_and_a_reversal_at_once_settle_one_way() -> None:
    m = funded_mission()
    for _ in range(4):
        approved = step(m.second, make_draft(m.first, m.line, 1_000), AllocationStep.APPROVE)
        outcomes = run_together(
            [
                partial(step, m.second, approved, AllocationStep.PAY),
                partial(step, m.admin, approved, AllocationStep.REVERSE, "Cancelled"),
            ]
        )
        assert sorted(outcomes) == ["PreconditionFailedError", "ok"]
        kinds = set(FundMovement.objects.filter(allocation=approved).values_list("kind", flat=True))
        assert kinds in ({"RESERVE", "SPEND"}, {"RESERVE", "RELEASE"})
    _adds_up(m.pool)


def test_two_connections_cannot_spend_and_release_the_same_reservation() -> None:
    """Straight to the table, past the service's own locks."""
    m = funded_mission()
    approved = step(m.second, make_draft(m.first, m.line), AllocationStep.APPROVE)

    def add(kind: str) -> None:
        with as_person(m.second):
            FundMovement.objects.create(
                fund_pool=m.pool,
                budget_line=m.line,
                allocation=approved,
                kind=kind,
                amount_minor=approved.amount_minor,
                actor=m.second,
            )

    assert (
        while_held(partial(step, m.second, approved, AllocationStep.PAY), partial(add, "RELEASE")) == "IntegrityError"
    )
    assert set(FundMovement.objects.filter(allocation=approved).values_list("kind", flat=True)) == {"RESERVE", "SPEND"}
    _adds_up(m.pool)

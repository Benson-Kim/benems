"""Rules that must hold when requests arrive together. Every task has its own connection and one starting line."""

from __future__ import annotations

from functools import partial

import pytest
from django.utils import timezone

from apps.finance.domain.enums import AllocationStatus
from apps.finance.models import FinancialRecord, FundMovement, FundPoolWithdrawal, MissionAllocation
from apps.finance.services import allocations, budget_lines, pools, records, withdrawals
from apps.platform.services.audit import verify_audit_chain
from tests.finance.support import (
    REASON,
    Treasury,
    a_student,
    at,
    balance_matches,
    count,
    fresh,
    new_pool,
    new_receipt,
    new_student,
    new_treasury,
)
from tests.scholarships.support import run_together

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_race,
    pytest.mark.django_db(transaction=True),
    pytest.mark.usefixtures("production_database"),
]


@pytest.fixture
def treasury(transactional_db: None) -> Treasury:
    return new_treasury()


def test_twenty_payments_of_sixty_percent_leave_forty(treasury: Treasury) -> None:
    rows = [treasury.approved(amount=60_000) for _ in range(10)]
    waiting = [treasury.granted(60_000) for _ in range(10)]
    treasury.fund(100_000)
    outcomes = run_together([partial(treasury.pay, r) for r in rows] + [partial(treasury.execute, w) for w in waiting])
    assert outcomes.count("ok") == 1, outcomes
    assert outcomes.count("InsufficientFundsError") == 19, outcomes
    assert balance_matches(treasury.pool) == 40_000
    paid = count(MissionAllocation, status="DISBURSED") + count(FundPoolWithdrawal, status="EXECUTED")
    assert paid == 1
    assert verify_audit_chain()[1] is None


def test_ten_people_paying_one_allocation_pay_it_once(treasury: Treasury) -> None:
    row = treasury.approved()
    treasury.fund(row.amount_minor * 10)
    seen = at(row.version)
    pay = partial(
        allocations.disburse_allocation,
        treasury.keeper,
        row.pk,
        fund_pool_id=treasury.pool.pk,
        reference="TT-1",
        expected=seen,
        now=timezone.now(),
    )
    outcomes = run_together([pay] * 10)
    assert outcomes.count("ok") == 1, outcomes
    assert set(outcomes) <= {"ok", "InvalidTransitionError", "PreconditionFailedError"}, outcomes
    assert fresh(row).status == AllocationStatus.DISBURSED
    assert count(FundMovement, allocation=row, kind="ALLOCATION_DISBURSEMENT") == 1
    assert balance_matches(treasury.pool) == row.amount_minor * 9


def test_ten_records_claiming_one_receipt_leave_one_holder(treasury: Treasury) -> None:
    receipt = new_receipt(treasury.event, treasury.budgeter)
    rows = [treasury.record() for _ in range(10)]
    outcomes = run_together(
        [
            partial(
                records.update_record,
                treasury.budgeter,
                row.pk,
                {"receipt_document_id": receipt.pk},
                expected=at(1),
                now=timezone.now(),
            )
            for row in rows
        ]
    )
    assert outcomes.count("ok") == 1, outcomes
    assert outcomes.count("ReceiptInUseError") == 9, outcomes
    assert count(FinancialRecord, receipt_document=receipt) == 1


def test_one_student_gets_one_allocation_however_many_ask(treasury: Treasury) -> None:
    student = new_student()
    outcomes = run_together([partial(treasury.draft, a_student(student))] * 6)
    assert outcomes.count("ok") == 1, outcomes
    assert outcomes.count("DuplicateAllocationError") == 5, outcomes


def test_deposits_and_a_payment_together_all_count(treasury: Treasury) -> None:
    row = treasury.approved()
    treasury.fund(row.amount_minor)
    outcomes = run_together([partial(treasury.pay, row), *[partial(treasury.fund, 1_000)] * 8])
    assert outcomes == ["ok"] * 9
    assert balance_matches(treasury.pool) == 8_000


def test_a_line_is_never_archived_under_a_new_charge(treasury: Treasury) -> None:
    for _ in range(3):
        line = treasury.line()
        archive = partial(
            budget_lines.archive_line, treasury.budgeter, line.pk, REASON, expected=at(1), now=timezone.now()
        )
        charge = partial(treasury.record, budget_line_id=line.pk)
        draft = partial(treasury.draft, budget_line_id=line.pk)
        outcomes = run_together([archive, charge, draft])
        used = count(FinancialRecord, budget_line=line) + count(MissionAllocation, budget_line=line)
        assert set(outcomes) <= {"ok", "ConflictError", "NotFoundError"}, outcomes
        assert (fresh(line).archived_at is None) == (used > 0), outcomes


def test_a_pool_is_never_archived_under_a_new_withdrawal(treasury: Treasury) -> None:
    for _ in range(3):
        pool = treasury.pool = new_pool(treasury.keeper)
        close = partial(pools.archive_pool, treasury.keeper, pool.pk, REASON, expected=at(1), now=timezone.now())
        outcomes = run_together([close, treasury.asked])
        assert sorted(outcomes) == ["ConflictError", "ok"], outcomes


def test_an_approval_and_an_edit_never_both_happen(treasury: Treasury) -> None:
    for _ in range(3):
        row = treasury.draft()
        edit = partial(
            allocations.edit_allocation,
            treasury.drafter,
            row.pk,
            {"amount_minor": 1},
            recipient=None,
            expected=at(1),
            now=timezone.now(),
        )
        approve = partial(allocations.approve_allocation, treasury.approver, row.pk, expected=at(1), now=timezone.now())
        outcomes = run_together([edit, approve])
        assert outcomes.count("ok") == 1, outcomes


def test_a_withdrawal_is_decided_once(treasury: Treasury) -> None:
    row = treasury.asked()
    outcomes = run_together(
        [
            partial(step, person, row.pk, note="Checked", expected=at(1), now=timezone.now())
            for step, person in (
                (withdrawals.approve_withdrawal, treasury.second),
                (withdrawals.reject_withdrawal, treasury.third),
            )
        ]
    )
    assert outcomes.count("ok") == 1, outcomes

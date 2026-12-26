from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

import pytest

from apps.finance.domain import rules
from apps.finance.domain.enums import AllocationStatus, RecipientKind, RecordKind, WithdrawalStatus
from apps.finance.domain.errors import CurrencyMismatchError, InsufficientFundsError, InvalidTransitionError
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.domain.money import Currency

PERSON = uuid.uuid4()


@pytest.mark.parametrize("amount", [0, -1, rules.MAX_MINOR + 1])
def test_an_amount_is_above_zero_and_small_enough_for_a_browser(amount: int) -> None:
    with pytest.raises(ValidationError):
        rules.check_amount(amount)
    assert rules.check_amount(rules.MAX_MINOR) == rules.MAX_MINOR


def test_a_balance_never_goes_below_zero_or_out_of_range() -> None:
    assert rules.balance_after(100, -100) == 0
    with pytest.raises(InsufficientFundsError):
        rules.balance_after(100, -101)
    with pytest.raises(ConflictError):
        rules.balance_after(rules.MAX_MINOR, 1)


def test_the_payment_day_is_judged_where_the_organization_works() -> None:
    late_evening_utc = datetime(2027, 3, 1, 22, 30, tzinfo=UTC)
    assert rules.check_occurred_on(date(2027, 3, 2), late_evening_utc) == date(2027, 3, 2)
    with pytest.raises(ValidationError):
        rules.check_occurred_on(date(2027, 3, 3), late_evening_utc)


def test_a_budget_line_never_switches_the_currency_unasked() -> None:
    kes, usd = Currency.KES, Currency.USD
    with pytest.raises(CurrencyMismatchError):
        rules.settle_currency(kes, requested=None, line=usd, amount_sent=True)
    with pytest.raises(CurrencyMismatchError):
        rules.settle_currency(kes, requested=kes, line=usd, amount_sent=True)
    with pytest.raises(ValidationError):
        rules.settle_currency(kes, requested=usd, line=usd, amount_sent=False)
    assert rules.settle_currency(kes, requested=usd, line=usd, amount_sent=True) == usd
    assert rules.settle_currency(kes, requested=None, line=kes, amount_sent=False) == kes


def test_only_an_expense_uses_a_budget_line() -> None:
    rules.check_line_use(RecordKind.EXPENSE, has_line=True)
    with pytest.raises(ValidationError):
        rules.check_line_use(RecordKind.INCOME, has_line=True)


@pytest.mark.parametrize(
    "recipient",
    [
        rules.Recipient(RecipientKind.BENEFICIARY),
        rules.Recipient(RecipientKind.BENEFICIARY, beneficiary_id=PERSON, recipient_count=1),
        rules.Recipient(RecipientKind.BENEFICIARY, beneficiary_id=PERSON, school_id=PERSON),
        rules.Recipient(RecipientKind.SCHOOL, school_id=PERSON),
        rules.Recipient(RecipientKind.SCHOOL, beneficiary_id=PERSON, recipient_count=2),
        rules.Recipient(RecipientKind.NEED, need_label="Books", recipient_count=0),
        rules.Recipient(RecipientKind.NEED, recipient_count=3),
    ],
)
def test_an_allocation_names_exactly_one_recipient(recipient: rules.Recipient) -> None:
    with pytest.raises(ValidationError):
        recipient.check()


def test_steps_happen_in_order_and_the_last_one_is_final() -> None:
    draft, approved, paid = AllocationStatus.DRAFT, AllocationStatus.APPROVED, AllocationStatus.DISBURSED
    allowed = {(draft, approved), (approved, draft), (approved, paid)}
    for before in AllocationStatus:
        for after in AllocationStatus:
            if (before, after) in allowed:
                assert rules.move_allocation(before, after) == after
            else:
                with pytest.raises(InvalidTransitionError):
                    rules.move_allocation(before, after)
    for settled in (WithdrawalStatus.EXECUTED, WithdrawalStatus.REJECTED, WithdrawalStatus.CANCELLED):
        for target in WithdrawalStatus:
            with pytest.raises(InvalidTransitionError):
                rules.move_withdrawal(settled, target)
    with pytest.raises(InvalidTransitionError):
        rules.move_withdrawal(WithdrawalStatus.PENDING, WithdrawalStatus.EXECUTED)


def test_drafters_are_added_once_and_in_order() -> None:
    first, second = uuid.uuid4(), uuid.uuid4()
    assert rules.with_drafter([first], second) == [first, second]
    assert rules.with_drafter([first, second], first) == [first, second]

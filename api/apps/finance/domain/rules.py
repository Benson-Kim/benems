"""The money rules. Nothing here reads a clock, a setting or a database: callers pass in what a rule needs."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from apps.finance.domain.enums import AllocationStatus, RecipientKind, RecordKind, WithdrawalStatus
from apps.finance.domain.errors import CurrencyMismatchError, InsufficientFundsError, InvalidTransitionError
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.domain.money import Currency

# The largest whole number a browser holds exactly, so an amount reads the same on both sides.
MAX_MINOR = 9_007_199_254_740_991
MAX_NEED = 80
MAX_POOL_CODE = 32
MAX_POOL_NAME = 150
MAX_TEXT = 300
MAX_COUNTERPARTY = 150
MAX_REFERENCE = 64
MAX_ALLOCATION_TEXT = 1000
MAX_RECIPIENTS = 1_000_000
ORGANIZATION_TIME = ZoneInfo("Africa/Nairobi")


def local_day(now: datetime) -> date:
    """The calendar day where the organization works, which starts three hours before the UTC day."""
    if now.tzinfo is None:
        raise ValueError("A naive time has no local day.")
    return now.astimezone(ORGANIZATION_TIME).date()


def day_text(day: date) -> str:
    """The way the pages write a day, such as 5 Jan 2027."""
    return f"{day.day} {day:%b %Y}"


def check_amount(amount_minor: int) -> int:
    if not 0 < amount_minor <= MAX_MINOR:
        raise ValidationError("Enter an amount above zero that is not too large to record.")
    return amount_minor


def check_occurred_on(day: date, now: datetime) -> date:
    if day > local_day(now):
        raise ValidationError("The payment date cannot be in the future.")
    return day


def balance_after(balance_minor: int, delta_minor: int) -> int:
    balance = balance_minor + delta_minor
    if balance < 0:
        raise InsufficientFundsError()
    if balance > MAX_MINOR:
        raise ConflictError("This amount would take the pool above the largest balance that can be recorded.")
    return balance


def settle_currency(
    current: Currency, *, requested: Currency | None, line: Currency | None, amount_sent: bool
) -> Currency:
    """The currency a record keeps after a change. A budget line never switches it unasked, and a new currency
    needs its own amount: the old number would mean another sum of money."""
    settled = requested or current
    if line is not None and line != settled:
        raise CurrencyMismatchError(f"This budget line is in {line}. Choose {line} and enter the amount in {line}.")
    if settled != current and not amount_sent:
        raise ValidationError(f"Enter the amount in {settled} as well.")
    return settled


def check_line_use(kind: RecordKind, *, has_line: bool) -> None:
    if has_line and kind != RecordKind.EXPENSE:
        raise ValidationError("Only an expense is charged to a budget line.")


@dataclass(frozen=True, slots=True)
class Recipient:
    """Whom an allocation is for: one named student, or a count of people at a school or with one need."""

    kind: RecipientKind
    beneficiary_id: uuid.UUID | None = None
    school_id: uuid.UUID | None = None
    need_label: str = ""
    recipient_count: int | None = None

    def check(self) -> Recipient:
        named = (self.beneficiary_id is not None, self.school_id is not None, bool(self.need_label))
        wanted = {
            RecipientKind.BENEFICIARY: (True, False, False),
            RecipientKind.SCHOOL: (False, True, False),
            RecipientKind.NEED: (False, False, True),
        }[self.kind]
        if named != wanted:
            raise ValidationError("Name exactly one recipient: a student, a school or a need.")
        if self.kind == RecipientKind.BENEFICIARY:
            if self.recipient_count is not None:
                raise ValidationError("An allocation to one student has no count.")
        elif self.recipient_count is None or not 0 < self.recipient_count <= MAX_RECIPIENTS:
            raise ValidationError("Enter how many people this supports, as a whole number above zero.")
        return self


_ALLOCATION_STEPS: Mapping[AllocationStatus, frozenset[AllocationStatus]] = {
    AllocationStatus.DRAFT: frozenset({AllocationStatus.APPROVED}),
    AllocationStatus.APPROVED: frozenset({AllocationStatus.DRAFT, AllocationStatus.DISBURSED}),
    AllocationStatus.DISBURSED: frozenset(),
}
_ALLOCATION_REFUSALS: Mapping[tuple[AllocationStatus, AllocationStatus], str] = {
    (AllocationStatus.APPROVED, AllocationStatus.APPROVED): "This allocation is already approved.",
    (AllocationStatus.DRAFT, AllocationStatus.DRAFT): "This allocation has no approval to withdraw.",
    (AllocationStatus.DRAFT, AllocationStatus.DISBURSED): "This allocation needs an approval before it is paid.",
}
_WITHDRAWAL_STEPS: Mapping[WithdrawalStatus, frozenset[WithdrawalStatus]] = {
    WithdrawalStatus.PENDING: frozenset({WithdrawalStatus.APPROVED, WithdrawalStatus.REJECTED}),
    WithdrawalStatus.APPROVED: frozenset({WithdrawalStatus.EXECUTED, WithdrawalStatus.REJECTED}),
}


def move_allocation(status: AllocationStatus, target: AllocationStatus) -> AllocationStatus:
    if target in _ALLOCATION_STEPS[status]:
        return target
    if status == AllocationStatus.DISBURSED:
        raise InvalidTransitionError("This allocation has been paid and can no longer change.")
    raise InvalidTransitionError(_ALLOCATION_REFUSALS.get((status, target)))


def check_draft(status: AllocationStatus, doing: str) -> None:
    if status == AllocationStatus.APPROVED:
        raise InvalidTransitionError(f"Withdraw the approval before {doing} this allocation.")
    if status == AllocationStatus.DISBURSED:
        raise InvalidTransitionError("This allocation has been paid and can no longer change.")


def move_withdrawal(status: WithdrawalStatus, target: WithdrawalStatus) -> WithdrawalStatus:
    if target in _WITHDRAWAL_STEPS.get(status, frozenset()):
        return target
    if status == WithdrawalStatus.PENDING:
        raise InvalidTransitionError("This withdrawal needs an approval before it is paid.")
    raise InvalidTransitionError(f"This withdrawal is already {status.lower()}.")


def with_drafter(drafted_by: Iterable[uuid.UUID], person: uuid.UUID) -> list[uuid.UUID]:
    """Everyone who ever wrote or changed an allocation, so that none of them can approve or pay it."""
    people = list(drafted_by)
    return people if person in people else [*people, person]

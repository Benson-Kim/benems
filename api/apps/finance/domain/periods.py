"""Fiscal years and periods, and which entries a period still takes.

A year is twelve whole months and a thirteenth period for adjustments, which shares the year's last day. An entry
reaches the thirteenth only when a person chooses it.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum

from apps.finance.domain.errors import InvalidTransitionError, PeriodClosedError
from apps.finance.domain.ledger import JournalSourceKind
from apps.finance.domain.rules import local_day
from apps.platform.domain.days import day_text
from apps.platform.domain.errors import ValidationError

MONTHS = 12
ADJUSTMENT_PERIOD = 13
DEFAULT_REOPEN_HOURS = 48
MAX_REOPEN_HOURS = 72
# Work that belongs to closing a period, which a period on its way to being closed still takes.
CLOSING_KINDS = frozenset(
    {JournalSourceKind.MANUAL_VOUCHER, JournalSourceKind.SAFEGUARDING_VOUCHER, JournalSourceKind.YEAR_END_CLOSE}
)


class FiscalPeriodStatus(StrEnum):
    OPEN = "OPEN"
    SOFT_CLOSE = "SOFT_CLOSE"
    HARD_CLOSED = "HARD_CLOSED"


@dataclass(frozen=True, slots=True)
class Period:
    id: uuid.UUID
    number: int
    starts_on: date
    ends_on: date
    status: FiscalPeriodStatus
    # Set while a closed period is open again. Once it has passed, the period takes nothing.
    reopen_expires_at: datetime | None = None

    def is_open(self, now: datetime) -> bool:
        return self.status == FiscalPeriodStatus.OPEN and (
            self.reopen_expires_at is None or now <= self.reopen_expires_at
        )

    def covers(self, day: date) -> bool:
        return self.starts_on <= day <= self.ends_on


@dataclass(frozen=True, slots=True)
class Slot:
    """Where an entry goes: a period and a day within it."""

    period: Period
    day: date


def check_admits(period: Period, kind: JournalSourceKind, day: date, now: datetime) -> None:
    if not period.covers(day):
        raise ValidationError(
            f"Choose a date from {day_text(period.starts_on)} to {day_text(period.ends_on)}, which this period covers."
        )
    if period.is_open(now) or (period.status == FiscalPeriodStatus.SOFT_CLOSE and kind in CLOSING_KINDS):
        return
    if period.status == FiscalPeriodStatus.OPEN:
        raise PeriodClosedError("The time this period was open again for has run out.")
    raise PeriodClosedError()


def _in_order(periods: Iterable[Period]) -> list[Period]:
    return sorted(periods, key=lambda period: (period.starts_on, period.number))


def slot_for(periods: Iterable[Period], wanted: date, now: datetime) -> Slot:
    """Where money that moved on ``wanted`` is counted: that day, or the start of the first open month after it.

    Never after today: a report up to today would leave out money that has already moved."""
    today = local_day(now)
    for period in _in_order(periods):
        if period.number != ADJUSTMENT_PERIOD and period.ends_on >= wanted and period.is_open(now):
            day = max(wanted, period.starts_on)
            if day <= today:
                return Slot(period, day)
            break
    if wanted >= today:
        raise PeriodClosedError(
            f"No fiscal period is open for {day_text(wanted)}. Ask finance staff to add or open one."
        )
    raise PeriodClosedError(
        f"No fiscal period is open for {day_text(wanted)} or for any day from then until today. "
        "Ask finance staff to add or open one."
    )


def contra_slot(periods: Iterable[Period], original: Slot, now: datetime) -> Slot:
    """Where an entry that two people undo is counted: with the original while its period is open, and otherwise on
    the first day of the earliest open period, so figures that were closed stay as they were reported.

    That day can come before the original's, and in the period for adjustments. Both people see it first."""
    if original.period.is_open(now):
        return original
    today = local_day(now)
    for period in _in_order(periods):
        if period.is_open(now) and period.starts_on <= today:
            return Slot(period, period.starts_on)
    raise PeriodClosedError("No fiscal period up to today is open. Ask finance staff to open one first.")


def correction_slot(periods: Iterable[Period], original: Slot, now: datetime) -> Slot:
    """Where the server undoes an entry of its own. Nobody looks at that day beforehand, so it is never before the
    original's nor in the period for adjustments."""
    return original if original.period.is_open(now) else slot_for(periods, original.day, now)


def moved_slot(
    periods: Iterable[Period], original: Slot, wanted: date, not_before: date | None, now: datetime
) -> Slot | None:
    """Where an entry goes once the day of what it counts is corrected, or None while it stays where it is.

    It moves only when both days still take entries, because undoing it on one day and counting it again in another
    month or year would leave it in both or in neither. ``not_before`` is the last day on which an earlier entry for
    the same thing was undone later than it was counted: until then that one still stands."""
    if not original.period.is_open(now) or (not_before is not None and wanted < not_before):
        return None
    for period in periods:
        if period.number != ADJUSTMENT_PERIOD and period.covers(wanted) and period.is_open(now):
            return Slot(period, wanted)
    return None


def _next_month(day: date) -> date:
    return date(day.year + day.month // 12, day.month % 12 + 1, 1)


def periods_of_year(starts_on: date) -> list[tuple[int, date, date]]:
    """Number, first day and last day of each period of the year that starts on this day."""
    if starts_on.day != 1:
        raise ValidationError("A fiscal year starts on the first day of a month.")
    found: list[tuple[int, date, date]] = []
    first = starts_on
    for number in range(1, MONTHS + 1):
        following = _next_month(first)
        found.append((number, first, following - timedelta(days=1)))
        first = following
    last_day = found[-1][2]
    return [*found, (ADJUSTMENT_PERIOD, last_day, last_day)]


def reopen_until(now: datetime, hours: int) -> datetime:
    if not 1 <= hours <= MAX_REOPEN_HOURS:
        raise ValidationError(f"A period opens again for between 1 and {MAX_REOPEN_HOURS} hours.")
    return now + timedelta(hours=hours)


_CLOSING = {
    FiscalPeriodStatus.SOFT_CLOSE: (FiscalPeriodStatus.OPEN, "Only an open period can be closed to daily entries."),
    FiscalPeriodStatus.HARD_CLOSED: (
        FiscalPeriodStatus.SOFT_CLOSE,
        "Close this period to daily entries before closing it for good.",
    ),
}


def close_to(status: FiscalPeriodStatus, target: FiscalPeriodStatus) -> FiscalPeriodStatus:
    needed, refusal = _CLOSING[target]
    if status != needed:
        raise InvalidTransitionError(refusal)
    return target


def check_reopenable(status: FiscalPeriodStatus) -> None:
    if status == FiscalPeriodStatus.OPEN:
        raise InvalidTransitionError("This period is not closed.")

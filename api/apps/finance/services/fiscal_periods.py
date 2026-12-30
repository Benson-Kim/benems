"""Fiscal years, and closing their periods. Closing one for good, or opening it again, takes two people."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from django.db import DatabaseError, transaction

from apps.finance.domain import periods as rules
from apps.finance.domain.periods import FiscalPeriodStatus
from apps.finance.models import FiscalPeriod, FiscalPeriodReopenApproval, FiscalYear
from apps.finance.services.context import (
    FISCAL_PERIOD,
    FISCAL_YEAR,
    Caller,
    changed_meanwhile,
    find,
    lock_for_ledger,
    save_or_explain,
    writing,
)
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.identity.services.custody import require_independent, require_still_trusted
from apps.platform.db.guards import refused_by_guard
from apps.platform.domain.errors import ConflictError
from apps.platform.records import VersionGuard

PERIOD = "Fiscal period"
REOPENING = "Request to open a period again"
OVERLAPS = "Part of this year already belongs to another fiscal year."


def create_year(user: AppUser, *, name: str, starts_on: date, now: datetime) -> FiscalYear:
    parts = rules.periods_of_year(starts_on)
    ends_on = parts[-1][2]
    with writing(user, now) as caller:
        decision = caller.authorize(Action.FINANCE_LEDGER_KEEP)
        with caller.elevated():
            if FiscalYear.objects.filter(starts_on__lte=ends_on, ends_on__gte=starts_on).exists():
                raise ConflictError(OVERLAPS)
            year = FiscalYear(
                name=name.strip(), starts_on=starts_on, ends_on=ends_on, created_by=user, created_at=now, updated_at=now
            )
            try:
                with transaction.atomic():
                    save_or_explain(
                        lambda: year.save(force_insert=True),
                        {"finance_year_unique_name": ConflictError("Another fiscal year already has this name.")},
                    )
            except DatabaseError as error:
                # Someone else added a year since the check above.
                if refused_by_guard(error):
                    raise ConflictError(OVERLAPS) from None
                raise
            for number, first, last in parts:
                FiscalPeriod.objects.create(
                    fiscal_year=year, number=number, starts_on=first, ends_on=last, created_at=now, updated_at=now
                )
        caller.finish(
            decision,
            "finance.fiscal_year.create",
            FISCAL_YEAR,
            year.pk,
            {"starts_on": starts_on.isoformat(), "ends_on": ends_on.isoformat()},
        )
        return year


def _held(caller: Caller, period_id: uuid.UUID, expected: VersionGuard) -> FiscalPeriod:
    period = lock_for_ledger(caller, FiscalPeriod, period_id, PERIOD)
    expected.check(period.version)
    return period


def soft_close(user: AppUser, period_id: uuid.UUID, *, expected: VersionGuard, now: datetime) -> FiscalPeriod:
    """Daily entries stop. Vouchers that finish the period are still taken."""
    with writing(user, now) as caller:
        decision = caller.authorize(Action.FINANCE_LEDGER_KEEP)
        period = _held(caller, period_id, expected)
        with caller.elevated():
            period.soft_close(user, now)
        caller.finish(decision, "finance.fiscal_period.soft_close", FISCAL_PERIOD, period.pk, {})
        return period


def request_hard_close(user: AppUser, period_id: uuid.UUID, *, expected: VersionGuard, now: datetime) -> FiscalPeriod:
    with writing(user, now) as caller:
        decision = caller.authorize(Action.FINANCE_LEDGER_KEEP)
        period = _held(caller, period_id, expected)
        with caller.elevated():
            period.ask_to_close(user, now)
        caller.finish(decision, "finance.fiscal_period.request_close", FISCAL_PERIOD, period.pk, {})
        return period


def _require_another(caller: Caller, asked_by: uuid.UUID) -> None:
    asker = caller.colleague(asked_by)
    require_still_trusted(asker)
    require_independent(caller.user, Action.FINANCE_LEDGER_APPROVE, asker, Action.FINANCE_LEDGER_KEEP, now=caller.now)


def approve_hard_close(user: AppUser, period_id: uuid.UUID, *, expected: VersionGuard, now: datetime) -> FiscalPeriod:
    def asker() -> list[uuid.UUID]:
        asked_by = find(FiscalPeriod.objects.all(), period_id, PERIOD).close_requested_by_id
        return [asked_by] if asked_by is not None else []

    with writing(user, now, people=asker) as caller:
        caller.authorize(Action.FINANCE_LEDGER_APPROVE)
        period = _held(caller, period_id, expected)
        rules.close_to(FiscalPeriodStatus(period.status), FiscalPeriodStatus.HARD_CLOSED)
        if period.close_requested_by_id is None:
            raise ConflictError("Nobody has asked to close this period for good yet.")
        decision = caller.authorize(Action.FINANCE_LEDGER_APPROVE, disallow=[period.close_requested_by_id])
        _require_another(caller, period.close_requested_by_id)
        with caller.elevated():
            period.hard_close(user, now)
        caller.finish(
            decision,
            "finance.fiscal_period.hard_close",
            FISCAL_PERIOD,
            period.pk,
            {"requested_by": str(period.close_requested_by_id)},
        )
        return period


def request_reopen(
    user: AppUser, period_id: uuid.UUID, *, reason: str, hours: int, now: datetime
) -> FiscalPeriodReopenApproval:
    rules.reopen_until(now, hours)
    with writing(user, now) as caller:
        decision = caller.authorize(Action.FINANCE_LEDGER_KEEP)
        period = lock_for_ledger(caller, FiscalPeriod, period_id, PERIOD)
        rules.check_reopenable(FiscalPeriodStatus(period.status))
        with caller.elevated():
            asked = FiscalPeriodReopenApproval.objects.create(
                fiscal_period=period,
                reason=reason.strip(),
                hours=hours,
                requested_by=user,
                created_at=now,
                updated_at=now,
            )
        caller.finish(
            decision,
            "finance.fiscal_period.request_reopen",
            FISCAL_PERIOD,
            period.pk,
            {"request_id": str(asked.pk), "hours": hours},
        )
        return asked


def approve_reopen(
    user: AppUser, request_id: uuid.UUID, *, expected: VersionGuard, now: datetime
) -> FiscalPeriodReopenApproval:
    """Opens the period from now, for the hours that were asked."""

    def asker() -> list[uuid.UUID]:
        return [find(FiscalPeriodReopenApproval.objects.all(), request_id, REOPENING).requested_by_id]

    with writing(user, now, people=asker) as caller:
        caller.authorize(Action.FINANCE_LEDGER_APPROVE)
        seen = find(FiscalPeriodReopenApproval.objects.all(), request_id, REOPENING)
        decision = caller.authorize(Action.FINANCE_LEDGER_APPROVE, disallow=[seen.requested_by_id])
        # Whoever holds the period decides about its requests, so the request needs no lock of its own.
        period = lock_for_ledger(caller, FiscalPeriod, seen.fiscal_period_id, PERIOD)
        with caller.elevated():
            asked = find(FiscalPeriodReopenApproval.objects.all(), request_id, REOPENING)
            expected.check(asked.version)
            rules.check_reopenable(FiscalPeriodStatus(period.status))
            if asked.approved_at is not None:
                raise changed_meanwhile()
            if period.soft_closed_at is not None and asked.created_at < period.soft_closed_at:
                raise ConflictError("This period was closed again after this request. Ask for it to be opened anew.")
        _require_another(caller, asked.requested_by_id)
        with caller.elevated():
            until = asked.approve(user, now)
            period.reopen(until, now)
        caller.finish(
            decision,
            "finance.fiscal_period.reopen",
            FISCAL_PERIOD,
            period.pk,
            {"request_id": str(asked.pk), "until": until.isoformat()},
        )
        return asked

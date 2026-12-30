"""Pools, events and the people who handle money, set up the way staff would do it: through the services."""

from __future__ import annotations

import itertools
import uuid
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any, ClassVar

from django.db import connection
from django.db.models import Model, Sum
from django.utils import timezone

from apps.beneficiaries.domain.values import BeneficiaryStage
from apps.beneficiaries.models import Beneficiary
from apps.documents.domain.purposes import Purpose
from apps.documents.models import Document
from apps.finance.db.chart import seed
from apps.finance.domain import periods
from apps.finance.domain.enums import BudgetCategory, RecipientKind, RecordKind, SupportKind
from apps.finance.domain.fx import FX_RATE_SCALE
from apps.finance.domain.rules import Recipient, local_day
from apps.finance.models import (
    ChartOfAccount,
    EventBudgetLine,
    FinancialRecord,
    FiscalPeriod,
    FiscalYear,
    FundMovement,
    FundPool,
    FundPoolRefund,
    FundPoolWithdrawal,
    FXConversionTransfer,
    FXRateQuote,
    JournalBatch,
    JournalLine,
    MissionAllocation,
)
from apps.finance.services import (
    allocations,
    budget_lines,
    fx_quotes,
    fx_transfers,
    pools,
    records,
    refunds,
    withdrawals,
)
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, ScopeNode
from apps.platform.domain.money import Currency
from apps.platform.records import ExpectedVersion
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import context_of, grant, register_scope
from tests.people import new_account, new_beneficiary, new_school

_serial = itertools.count(1)
REASON = "A reason worth recording"


def at(version: int) -> ExpectedVersion:
    return ExpectedVersion(version)


def fresh[M: Model](row: M) -> M:
    with rls_transaction(SYSTEM_CONTEXT):
        return type(row)._default_manager.get(pk=row.pk)


def count(model: type[Model], **where: object) -> int:
    with rls_transaction(SYSTEM_CONTEXT):
        return model._default_manager.filter(**where).count()


def new_event(name: str = "") -> ScopeNode:
    return register_scope(ScopeType.EVENT, name or f"Mission trip {next(_serial)}")


def on_event(role: Role, event: ScopeNode, **extra: Any) -> AppUser:
    user = new_account(f"{role.value} {next(_serial)}")
    grant(user, role, ScopeType.EVENT, scope_id=event.pk, scope_ref=event.name, **extra)
    return user


def across(role: Role, **extra: Any) -> AppUser:
    user = new_account(f"{role.value} {next(_serial)}")
    grant(user, role, **extra)
    return user


def new_student(name: str = "Zawadi Example", **extra: Any) -> Beneficiary:
    return new_beneficiary(new_school(), name, **{"stage": BeneficiaryStage.COLLEGE.value, **extra})


def new_receipt(event: ScopeNode, by: AppUser, **extra: Any) -> Document:
    """A file that has been through the checks, unless ``extra`` says otherwise."""
    values: dict[str, Any] = {
        "purpose": Purpose.RECEIPT.value,
        "scope_type": ScopeType.EVENT.value,
        "scope_id": event.pk,
        "file_name": "receipt.pdf",
        "kind": "pdf",
        "status": Document.Status.AVAILABLE,
        "output_key": f"clean/{uuid.uuid4().hex}",
        "clean_size": 10,
        "available_at": timezone.now(),
        "created_by": by,
        **extra,
    }
    with rls_transaction(SYSTEM_CONTEXT):
        return Document.objects.create(**values)


def balance_matches(pool: FundPool) -> int:
    """The pool's balance, after checking that its movements add up to it."""
    with rls_transaction(SYSTEM_CONTEXT):
        moved = FundMovement.objects.filter(fund_pool=pool).aggregate(total=Sum("delta_minor"))["total"] or 0
    held = fresh(pool).balance_minor
    assert held == moved
    return held


@dataclass(slots=True)
class Treasury:
    """One event with its own staff, three people who may use the pools, and a pool of KES."""

    event: ScopeNode
    drafter: AppUser
    approver: AppUser
    budgeter: AppUser
    keeper: AppUser
    second: AppUser
    third: AppUser
    pool: FundPool

    def fund(self, amount: int, pool: FundPool | None = None) -> None:
        pools.deposit(
            self.keeper, (pool or self.pool).pk, amount_minor=amount, reference="Bank slip", now=timezone.now()
        )

    def line(self, *, currency: Currency = Currency.KES, event: ScopeNode | None = None) -> EventBudgetLine:
        return budget_lines.create_line(
            self.budgeter if event is None else across(Role.EVENT_COORDINATOR),
            (event or self.event).pk,
            category=BudgetCategory.MEALS,
            description="Lunch for volunteers",
            currency=currency,
            planned_minor=500_000,
            now=timezone.now(),
        )

    def record(self, **extra: Any) -> FinancialRecord:
        return records.create_record(self.budgeter, self.event.pk, details(**extra), now=timezone.now())

    def draft(
        self,
        recipient: Recipient | None = None,
        *,
        amount: int = 60_000,
        by: AppUser | None = None,
        **extra: Any,
    ) -> MissionAllocation:
        return allocations.create_allocation(
            by or self.drafter,
            self.event.pk,
            allocations.AllocationDetails(
                recipient=recipient or a_need(),
                support_kind=extra.pop("support_kind", SupportKind.SUPPORT),
                description=extra.pop("description", "One term of supplies"),
                currency=extra.pop("currency", Currency.KES),
                amount_minor=amount,
                **extra,
            ),
            now=timezone.now(),
        )

    def approve(self, row: MissionAllocation, by: AppUser | None = None) -> MissionAllocation:
        return allocations.approve_allocation(
            by or self.approver, row.pk, expected=at(fresh(row).version), now=timezone.now()
        )

    def approved(self, recipient: Recipient | None = None, **extra: Any) -> MissionAllocation:
        return self.approve(self.draft(recipient, **extra))

    def pay(self, row: MissionAllocation, by: AppUser | None = None, pool: FundPool | None = None) -> MissionAllocation:
        return allocations.disburse_allocation(
            by or self.keeper,
            row.pk,
            fund_pool_id=(pool or self.pool).pk,
            reference="TT-1",
            expected=at(fresh(row).version),
            now=timezone.now(),
        )

    def paid(self, recipient: Recipient | None = None, **extra: Any) -> MissionAllocation:
        row = self.approved(recipient, **extra)
        self.fund(row.amount_minor)
        return self.pay(row)

    def asked(self, amount: int = 60_000, by: AppUser | None = None) -> FundPoolWithdrawal:
        return withdrawals.request_withdrawal(
            by or self.keeper,
            self.pool.pk,
            amount_minor=amount,
            purpose="Bank charges",
            reference="WD-1",
            now=timezone.now(),
        )

    def granted(self, amount: int = 60_000) -> FundPoolWithdrawal:
        row = self.asked(amount)
        return withdrawals.approve_withdrawal(
            self.second, row.pk, note="", expected=at(row.version), now=timezone.now()
        )

    def execute(self, row: FundPoolWithdrawal, by: AppUser | None = None) -> FundPoolWithdrawal:
        return withdrawals.execute_withdrawal(
            by or self.third, row.pk, expected=at(fresh(row).version), now=timezone.now()
        )

    def quote(
        self, base: Currency, quote: Currency, rate_scaled: int, *, day: date | None = None, approved: bool = True
    ) -> FXRateQuote:
        """A rate in use, unless ``approved`` is False and it needs a second person."""
        now = timezone.now()
        row = fx_quotes.record_quote(
            self.keeper,
            fx_quotes.QuoteDetails(base, quote, rate_scaled, day or local_day(now), "Central bank"),
            now=now,
        )
        if approved and not row.is_usable:
            row = fx_quotes.approve_quote(self.second, row.pk, expected=at(row.version), now=now)
        return row

    def started(
        self,
        source: FundPool,
        dest: FundPool,
        quote: FXRateQuote,
        amount: int,
        *,
        valued_by: FXRateQuote | None = None,
        **fees: int,
    ) -> FXConversionTransfer:
        return fx_transfers.initiate_fx_transfer(
            self.keeper,
            fx_transfers.TransferDetails(
                source.pk,
                dest.pk,
                quote.pk,
                amount,
                functional_quote_id=valued_by.pk if valued_by else None,
                reference="FX-1",
                **fees,
            ),
            now=timezone.now(),
        )

    def agreed(self, row: FXConversionTransfer) -> FXConversionTransfer:
        return fx_transfers.approve_fx_transfer(self.second, row.pk, expected=at(row.version), now=timezone.now())

    def settle(self, row: FXConversionTransfer, by: AppUser | None = None) -> FXConversionTransfer:
        return fx_transfers.settle_fx_transfer(
            by or self.third, row.pk, expected=at(fresh(row).version), now=timezone.now()
        )

    def spend(self, amount: int, pool: FundPool | None = None) -> FundMovement:
        """An allocation paid from the pool, as the movement that left it."""
        pool = pool or self.pool
        row = self.pay(self.approved(amount=amount, currency=Currency(pool.currency)), pool=pool)
        with rls_transaction(SYSTEM_CONTEXT):
            return FundMovement.objects.get(allocation=row, fund_pool__isnull=False)

    def returned(self, payment: FundMovement, amount: int, by: AppUser | None = None) -> FundPoolRefund:
        """Money somebody says came back. ``payment`` is the movement that left the pool."""
        assert payment.fund_pool_id is not None
        return refunds.record_refund(
            by or self.keeper,
            payment.fund_pool_id,
            payment.pk,
            amount_minor=amount,
            reference="RF-1",
            now=timezone.now(),
        )

    def confirm(self, row: FundPoolRefund, by: AppUser | None = None) -> FundPoolRefund:
        return refunds.confirm_refund(by or self.second, row.pk, expected=at(row.version), now=timezone.now())

    def refund(self, payment: FundMovement, amount: int) -> FundPoolRefund:
        """Part of a payment back in the pool it left."""
        return self.confirm(self.returned(payment, amount))


def new_pool(by: AppUser, currency: Currency = Currency.KES) -> FundPool:
    return pools.create_pool(
        by, code=f"pool-{next(_serial)}", name="Mission fund", currency=currency, now=timezone.now()
    )


class FixedRates:
    """What the tests take each currency to be worth in shillings."""

    WORTH: ClassVar[dict[Currency, int]] = {
        Currency.KES: FX_RATE_SCALE,
        Currency.USD: 129 * FX_RATE_SCALE + FX_RATE_SCALE // 2,
        Currency.EUR: 140 * FX_RATE_SCALE,
        Currency.GBP: 165 * FX_RATE_SCALE,
    }

    def rate(self, currency: Currency, day: date) -> int | None:
        return self.WORTH.get(currency)


def open_books(by: AppUser) -> FiscalYear:
    """The chart of accounts, which a test that empties tables removes, and a year that covers yesterday and the
    months after today."""
    start = (local_day(timezone.now()).replace(day=1) - timedelta(days=1)).replace(day=1)
    with rls_transaction(replace(context_of(by), is_system=True)):
        seed(ChartOfAccount.objects)
        held = FiscalYear.objects.filter(starts_on=start).first()
        if held is not None:
            return held
        parts = periods.periods_of_year(start)
        year = FiscalYear.objects.create(name=f"From {start}", starts_on=start, ends_on=parts[-1][2], created_by=by)
        FiscalPeriod.objects.bulk_create(
            FiscalPeriod(fiscal_year=year, number=number, starts_on=first, ends_on=last)
            for number, first, last in parts
        )
        return year


def new_treasury(event: ScopeNode | None = None) -> Treasury:
    event = event or new_event()
    keeper = across(Role.LEADERSHIP_COORDINATOR)
    open_books(keeper)
    return Treasury(
        event=event,
        drafter=on_event(Role.MISSION_COORDINATOR, event),
        approver=on_event(Role.MISSION_COORDINATOR, event),
        budgeter=on_event(Role.EVENT_COORDINATOR, event),
        keeper=keeper,
        second=across(Role.LEADERSHIP_COORDINATOR),
        third=across(Role.LEADERSHIP_COORDINATOR),
        pool=new_pool(keeper),
    )


def a_need(label: str = "Sanitary supplies", people: int = 120) -> Recipient:
    return Recipient(RecipientKind.NEED, need_label=label, recipient_count=people)


def a_student(student: Beneficiary) -> Recipient:
    return Recipient(RecipientKind.BENEFICIARY, beneficiary_id=student.pk)


def details(**extra: Any) -> records.RecordDetails:
    values: dict[str, Any] = {
        "kind": RecordKind.EXPENSE,
        "description": "Hall deposit",
        "counterparty": "Synthetic Hall Ltd",
        "reference": f"INV-{next(_serial)}",
        "currency": Currency.KES,
        "amount_minor": 20_000,
        "occurred_on": yesterday(),
        **extra,
    }
    return records.RecordDetails(**values)


def yesterday() -> date:
    return timezone.localdate() - timedelta(days=1)


def forget_every_entry() -> None:
    """Leaves the money as a database had it before the ledger."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("RESET ROLE")
        for model in (JournalLine, JournalBatch):
            table = model._meta.db_table
            cursor.execute(f"ALTER TABLE {table} DISABLE TRIGGER USER")
            model.objects.all()._raw_delete("default")
            cursor.execute(f"ALTER TABLE {table} ENABLE TRIGGER USER")
            cursor.execute(f"ALTER TABLE {table} DISABLE TRIGGER {table}_no_truncate")

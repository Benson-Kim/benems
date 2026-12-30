"""Posts entries to the general ledger. Every other service hands its entry to ``post``.

An entry is written with the server's rights, because recording a payment on an event gives nobody a right to the
accounts. The caller has authorized the work it records, and the entry names them. The fiscal period is the last
record locked, so posting never holds up anyone who still has to find what they are changing.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime

from django.db import connection
from django.db.models import F, Max, Q, Sum

from apps.finance.domain import ledger, periods, posting
from apps.finance.domain.enums import BudgetCategory, RecordKind, SupportKind
from apps.finance.domain.fx import CASH_ACCOUNTS, Basis, Settlement
from apps.finance.domain.ledger import JournalSourceKind, Line
from apps.finance.domain.periods import Period, Slot
from apps.finance.domain.rules import MAX_TEXT, local_day
from apps.finance.locks import Step, before_locking
from apps.finance.models import (
    ChartOfAccount,
    EventBudgetLine,
    FinancialRecord,
    FiscalPeriod,
    FundMovement,
    FundPool,
    JournalBatch,
    JournalLine,
    MissionAllocation,
)
from apps.finance.services import lots
from apps.finance.services.context import Caller
from apps.finance.services.rates import rate_on
from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError
from apps.platform.domain.money import Currency

# Each payment takes two entries to move, and one request has to finish them all.
MAX_MOVED_PAYMENTS = 50
# A change to any of these changes what an event record is counted as.
COUNTED_FIELDS = frozenset({"kind", "currency", "amount_minor", "occurred_on", "budget_line_id"})


@dataclass(frozen=True, slots=True)
class Entry:
    kind: JournalSourceKind
    description: str
    lines: Sequence[Line]
    movement_id: uuid.UUID | None = None
    record_id: uuid.UUID | None = None
    origin_id: uuid.UUID | None = None
    reverses_id: uuid.UUID | None = None
    voucher_id: uuid.UUID | None = None
    committee_id: uuid.UUID | None = None
    committee_scope_kind: str | None = None
    is_sealed: bool = False


# --- Periods --------------------------------------------------------------------------------------


def hold_open_periods(*also: uuid.UUID) -> list[Period]:
    """Every open period, and those named, kept from being closed until this work commits. Call it with system
    rights."""
    before_locking(Step.FISCAL_PERIOD)
    if connection.vendor != "postgresql":
        return [row.facts() for row in FiscalPeriod.objects.all()]
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT id FROM finance_fiscalperiod WHERE status = 'OPEN' OR id = ANY (%s) ORDER BY id FOR SHARE",
            [list(also)],
        )
        held = [row[0] for row in cursor.fetchall()]
    return [row.facts() for row in FiscalPeriod.objects.filter(pk__in=held)]


# --- Posting --------------------------------------------------------------------------------------


def value(lines: Sequence[Line], day: date) -> list[Line]:
    """Lines as they are when the caller has valued them already, and otherwise at the rates of ``day``."""
    if all(line.functional_minor for line in lines):
        return list(lines)
    currencies = {line.currency for line in lines}
    return ledger.value_lines(lines, {currency: rate_on(currency, day) for currency in currencies})


def accounts_for(lines: Sequence[Line]) -> dict[str, ChartOfAccount]:
    """The accounts these lines name, kept open until this work commits. Call it with system rights."""
    codes = sorted({line.account for line in lines})
    before_locking(Step.LEDGER_ACCOUNT)
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT id FROM finance_chartofaccount WHERE code = ANY (%s) ORDER BY id FOR SHARE", [codes])
    found = {row.code: row for row in ChartOfAccount.objects.filter(code__in=codes)}
    for line in lines:
        account = found.get(line.account)
        if account is None or not account.is_posting_allowed:
            raise ConflictError(f"Account {line.account} takes no entries. Ask finance staff to open it.")
        if account.currency_lock not in {"", line.currency}:
            raise ConflictError(f"Account {line.account} holds {account.currency_lock} only.")
    return found


def post(entry: Entry, slot: Slot, *, by: AppUser, now: datetime) -> JournalBatch:
    """Write one entry. Call it with system rights, holding the slot's period."""
    periods.check_admits(slot.period, entry.kind, slot.day, now)
    ledger.check_balanced(entry.lines)
    accounts = accounts_for(entry.lines)
    batch = JournalBatch.objects.create(
        source_kind=entry.kind.value,
        description=entry.description,
        fiscal_period_id=slot.period.id,
        accounting_date=slot.day,
        line_count=len(entry.lines),
        reverses_batch_id=entry.reverses_id,
        source_movement_id=entry.movement_id,
        source_financial_record_id=entry.record_id,
        origin_batch_id=entry.origin_id,
        voucher_id=entry.voucher_id,
        committee_id=entry.committee_id,
        committee_scope_kind=entry.committee_scope_kind,
        is_safeguarding_sealed=entry.is_sealed,
        posted_by=by,
        posted_at=now,
    )
    JournalLine.objects.bulk_create(
        JournalLine(
            batch=batch,
            position=position,
            account=accounts[line.account],
            currency=line.currency.value,
            debit_minor=line.debit_minor,
            credit_minor=line.credit_minor,
            functional_debit_minor=line.functional_debit_minor,
            functional_credit_minor=line.functional_credit_minor,
            fx_rate_scaled=line.fx_rate_scaled,
        )
        for position, line in enumerate(entry.lines, start=1)
    )
    return batch


def lines_of(batch: JournalBatch) -> list[Line]:
    return [line.facts() for line in batch.lines.select_related("account").order_by("position")]


def contra_entry(batch: JournalBatch, *, description: str = "", voucher_id: uuid.UUID | None = None) -> Entry:
    return Entry(
        JournalSourceKind.REVERSAL,
        description or f"Reversal: {batch.description}"[:MAX_TEXT],
        ledger.contra_lines(lines_of(batch)),
        reverses_id=batch.pk,
        voucher_id=voucher_id,
        committee_id=batch.committee_id,
        committee_scope_kind=batch.committee_scope_kind,
        is_sealed=batch.is_safeguarding_sealed,
    )


def slot_of(batch: JournalBatch) -> Slot:
    return Slot(batch.fiscal_period.facts(), batch.accounting_date)


# --- Fund pools -----------------------------------------------------------------------------------


def _paying_pool(movement: FundMovement) -> FundPool:
    if movement.fund_pool is None:
        raise ValueError("An entry is made from the leg of the fund pool.")
    return movement.fund_pool


def _post_movement(
    kind: JournalSourceKind,
    movement: FundMovement,
    lines: list[Line],
    description: str,
    day: date,
    open_periods: Sequence[Period],
    *,
    now: datetime,
    cost_minor: int | None = None,
) -> JournalBatch:
    slot = periods.slot_for(open_periods, day, now)
    valued = value(lines, slot.day)
    if cost_minor is not None:
        valued = posting.at_cost(valued, Currency(movement.currency), cost_minor)
    entry = Entry(kind, description, valued, movement_id=movement.pk)
    return post(entry, slot, by=movement.recorded_by, now=now)


def movement_entry(
    movement: FundMovement, open_periods: Sequence[Period], *, day: date, now: datetime, cost_minor: int | None = None
) -> JournalBatch:
    """The entry for money that a pool received or paid. ``movement`` is the pool's leg, and ``cost_minor`` what its
    lots say the money cost. Without it the payment leaves the bank account at the worth of its day."""
    currency, amount = Currency(movement.currency), abs(movement.delta_minor)
    pool = _paying_pool(movement)
    if movement.allocation_id is not None:
        allocation = MissionAllocation.objects.only("support_kind").get(pk=movement.allocation_id)
        support = SupportKind(allocation.support_kind)
        return _post_movement(
            JournalSourceKind.ALLOCATION_DISBURSEMENT,
            movement,
            posting.disbursement_lines(currency, amount, support),
            f"Allocation paid from {pool.code}",
            day,
            open_periods,
            now=now,
            cost_minor=cost_minor,
        )
    if movement.withdrawal_id is not None:
        return _post_movement(
            JournalSourceKind.POOL_WITHDRAWAL,
            movement,
            posting.withdrawal_lines(currency, amount),
            f"Withdrawal from {pool.code}",
            day,
            open_periods,
            now=now,
            cost_minor=cost_minor,
        )
    return _post_movement(
        JournalSourceKind.POOL_DEPOSIT,
        movement,
        posting.deposit_lines(currency, amount),
        f"Deposit to {pool.code}",
        day,
        open_periods,
        now=now,
    )


# --- Event records --------------------------------------------------------------------------------


def _record_lines(record: FinancialRecord) -> list[Line]:
    category = None
    if record.budget_line_id is not None:
        line = EventBudgetLine.objects.values_list("category", flat=True).get(pk=record.budget_line_id)
        category = BudgetCategory(line)
    return posting.event_record_lines(Currency(record.currency), record.amount_minor, RecordKind(record.kind), category)


def _amounts(lines: Sequence[Line]) -> list[tuple[str, str, int, int]]:
    return [(line.account, line.currency, line.debit_minor, line.credit_minor) for line in lines]


def _undone_later(first: JournalBatch) -> date | None:
    """The last day on which an entry of this record was undone after the day it was counted on. Until then that
    entry still stands, so counting the record earlier would count it twice."""
    undone = JournalBatch.objects.filter(
        Q(reverses_batch=first) | Q(reverses_batch__origin_batch=first),
        accounting_date__gt=F("reverses_batch__accounting_date"),
    )
    last: date | None = undone.aggregate(last=Max("accounting_date"))["last"]
    return last


def settle_record(
    record: FinancialRecord,
    changed: Collection[str],
    open_periods: Sequence[Period],
    *,
    by: AppUser,
    now: datetime,
) -> None:
    """Make the ledger count this record as it is after ``changed``. Call it with system rights.

    An entry never changes, so a corrected record undoes the entry that stands and posts another. Unless the entry can
    move to a corrected day, both have one date and one exchange rate, so nothing moves between periods and only what
    was corrected changes. A change that leaves accounts, amounts and the day alone posts nothing."""
    first = JournalBatch.objects.filter(source_financial_record=record).first()
    standing = None
    if first is not None:
        entries = JournalBatch.objects.filter(pk=first.pk) | JournalBatch.objects.filter(origin_batch=first)
        standing = entries.filter(reversed_by__isnull=True).select_related("fiscal_period").first()
    lines = _record_lines(record) if record.archived_at is None else None
    if standing is not None:
        before, counted_in = lines_of(standing), slot_of(standing)
        slot = None
        if first is not None and lines is not None and "occurred_on" in changed:
            slot = periods.moved_slot(open_periods, counted_in, record.occurred_on, _undone_later(first), now)
        if lines is not None and slot is None and _amounts(lines) == _amounts(before):
            return
        undone_in = periods.correction_slot(open_periods, counted_in, now)
        post(contra_entry(standing), undone_in, by=by, now=now)
        if lines is not None and slot is None:
            slot = undone_in
            rates = {line.currency: line.fx_rate_scaled for line in before}
            if all(line.currency in rates for line in lines):
                lines = ledger.value_lines(lines, rates)
    elif lines is not None:
        undone_on = _undone_later(first) if first is not None else None
        slot = periods.slot_for(open_periods, max(record.occurred_on, undone_on or record.occurred_on), now)
    if lines is None or slot is None:
        return
    entry = Entry(
        JournalSourceKind.EVENT_RECORD,
        "Event income" if record.kind == RecordKind.INCOME else "Event expense",
        value(lines, slot.day),
    )
    source = replace(entry, record_id=record.pk) if first is None else replace(entry, origin_id=first.pk)
    post(source, slot, by=by, now=now)


def count_record(caller: Caller, record: FinancialRecord, changed: Collection[str]) -> None:
    """Called once the record is saved, before the audit event."""
    if not COUNTED_FIELDS.isdisjoint(changed) or "archived_at" in changed:
        with caller.elevated():
            settle_record(record, changed, hold_open_periods(), by=caller.user, now=caller.now)


def count_line(caller: Caller, line: EventBudgetLine, was: BudgetCategory) -> None:
    """Called once a budget line is saved in another category, before the audit event: what was paid under it moves to
    the account of that category. The caller holds the line, so no payment joins it meanwhile."""
    with caller.elevated():
        charged = FinancialRecord.objects.filter(budget_line=line, archived_at__isnull=True).order_by("id")
        moves = posting.EVENT_COSTS[was] != posting.EVENT_COSTS[BudgetCategory(line.category)]
        # On the same account only payments from before the ledger have something to post, and the database wants them
        # counted before it takes the change.
        affected = charged if moves else charged.filter(journal_batch__isnull=True)
        ids = list(affected.values_list("pk", flat=True))
        if moves and len(ids) > MAX_MOVED_PAYMENTS:
            raise ConflictError(
                f"More than {MAX_MOVED_PAYMENTS} payments are charged to this line, too many to move at once. "
                f"Add a line in the right category and move payments to it until {MAX_MOVED_PAYMENTS} are left, "
                "then change this one."
            )
        before_locking(Step.RECORD, ids)
        records = list(charged.filter(pk__in=ids).select_for_update())
        held = hold_open_periods() if records else []
        for record in records:
            settle_record(record, {"budget_line_id"}, held, by=caller.user, now=caller.now)


def count_movement(caller: Caller, movement: FundMovement) -> None:
    """Called once every leg is written, before the audit event. Whatever moves money of a pool ends here, so none
    leaves or enters without its cost."""
    currency, amount = Currency(movement.currency), movement.delta_minor
    with caller.elevated():
        cost = lots.draw(movement) if amount < 0 else None
        batch = movement_entry(
            movement, hold_open_periods(), day=local_day(caller.now), now=caller.now, cost_minor=cost
        )
        if amount > 0:
            banked = batch.lines.get(account__code=CASH_ACCOUNTS[currency])
            lots.add(movement, Basis(amount, amount, banked.functional_debit_minor), origin=currency)


def count_exchange(caller: Caller, settlement: Settlement, out: FundMovement, into: FundMovement) -> JournalBatch:
    """One entry for both sides of an exchange, dated the day it is settled."""
    with caller.elevated():
        cost = lots.draw(out)
        batch = _post_movement(
            JournalSourceKind.FX_CONVERSION,
            out,
            posting.exchange_lines(settlement),
            f"{out.currency} exchanged for {into.currency}",
            local_day(caller.now),
            hold_open_periods(),
            now=caller.now,
            cost_minor=cost,
        )
        lots.add(into, settlement.lot_basis, origin=Currency(out.currency))
        return batch


def count_refund(caller: Caller, payment: FundMovement, refund: FundMovement) -> None:
    """Called once every leg is written, before the audit event. Both movements are legs of the pool that paid."""
    currency, amount = Currency(refund.currency), refund.delta_minor
    with caller.elevated():
        cost = lots.restore(payment, refund)
        posted = posting.PaymentPosted.of(lines_of(JournalBatch.objects.get(source_movement=payment)))
        earlier = JournalLine.objects.filter(
            batch__source_movement__refunds=payment, account__code=posted.spent_on
        ).aggregate(amount=Sum("credit_minor"), worth=Sum("functional_credit_minor"))
        returned = Basis(int(earlier["amount"] or 0), int(earlier["amount"] or 0), int(earlier["worth"] or 0))
        _post_movement(
            JournalSourceKind.POOL_REFUND,
            refund,
            posting.refund_lines(posted, currency, amount, returned=returned, cost_minor=cost),
            f"Refund to {_paying_pool(refund).code}",
            local_day(caller.now),
            hold_open_periods(),
            now=caller.now,
        )

"""The general ledger as people read it: accounts, periods, vouchers, entries and the trial balance.

``is_answer``: the row answers a write, which has counted it towards the person's reading limits already."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from django.db.models import Prefetch, Sum

from apps.finance.domain import periods as rules
from apps.finance.domain.errors import PeriodClosedError
from apps.finance.domain.ledger import Line, VoucherStatus, contra_lines
from apps.finance.domain.periods import FiscalPeriodStatus, Period, Slot
from apps.finance.models import (
    ChartOfAccount,
    FiscalPeriod,
    FiscalPeriodReopenApproval,
    FiscalYear,
    JournalBatch,
    JournalLine,
    ManualJournalVoucher,
    ManualJournalVoucherLine,
)
from apps.finance.selectors.pages import PageOf
from apps.finance.services import journal
from apps.finance.services.chart import why_posting_is_fixed, with_children
from apps.finance.services.context import (
    FISCAL_PERIOD,
    FISCAL_YEAR,
    JOURNAL_ENTRY,
    LEDGER_ACCOUNT,
    VOUCHER,
    Caller,
    colleagues,
    find,
    ids_of,
    reading,
)
from apps.finance.services.vouchers import records_behind, why_not_reversible
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.services.paging import Keyset, cursor_page

ACCOUNTS = Keyset("finance.accounts", ("code", "id"))
YEARS = Keyset("finance.fiscal-years", ("-starts_on", "-id"))
VOUCHERS = Keyset("finance.vouchers", ("-created_at", "-id"))
BATCHES = Keyset("finance.journal-entries", ("-accounting_date", "-posted_at", "-id"))
People = Mapping[uuid.UUID, str]


@dataclass(frozen=True, slots=True)
class AccountView:
    row: ChartOfAccount
    posting_refusal: str | None


@dataclass(frozen=True, slots=True)
class PeriodView:
    row: FiscalPeriod
    takes_entries: bool
    reopen_requests: Sequence[FiscalPeriodReopenApproval]
    people: People


@dataclass(frozen=True, slots=True)
class YearView:
    row: FiscalYear
    periods: list[PeriodView]


@dataclass(frozen=True, slots=True)
class ReopenView:
    row: FiscalPeriodReopenApproval
    people: People


@dataclass(frozen=True, slots=True)
class LineView:
    account: ChartOfAccount
    facts: Line


@dataclass(frozen=True, slots=True)
class VoucherView:
    row: ManualJournalVoucher
    lines: list[LineView]
    batch_id: uuid.UUID | None
    people: People


@dataclass(frozen=True, slots=True)
class BatchView:
    row: JournalBatch
    lines: list[LineView]
    reversed_by_id: uuid.UUID | None
    # A request to undo it that still waits for a second person.
    reversal_voucher_id: uuid.UUID | None
    # Where undoing it would be counted if it were approved now, or why it cannot be undone here.
    reversal: Slot | None
    refusal: str | None
    people: People


@dataclass(frozen=True, slots=True)
class BalanceRow:
    account: ChartOfAccount
    currency: str
    debit_minor: int
    credit_minor: int
    functional_debit_minor: int
    functional_credit_minor: int


@dataclass(frozen=True, slots=True)
class TrialBalance:
    as_of: date
    rows: list[BalanceRow]
    # Said the same way of every day: anything that changed with the day would tell when there was such an entry.
    leaves_out_sealed: bool


# --- Accounts -------------------------------------------------------------------------------------


def _account_view(row: ChartOfAccount) -> AccountView:
    has_children: bool = getattr(row, "has_children")  # noqa: B009
    return AccountView(row, why_posting_is_fixed(row, has_children=has_children))


def list_accounts(user: AppUser, *, cursor: str | None, limit: int, now: datetime) -> PageOf[AccountView]:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_LEDGER_VIEW)
        page = cursor_page(with_children(), ACCOUNTS, cursor=cursor, limit=limit)
        caller.disclose(LEDGER_ACCOUNT, ids_of(page.items))
        return PageOf([_account_view(row) for row in page.items], page.next_cursor)


def get_account(user: AppUser, account_id: uuid.UUID, *, now: datetime, is_answer: bool = False) -> AccountView:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_LEDGER_VIEW)
        row = find(with_children(), account_id, "Account")
        if not is_answer:
            caller.disclose(LEDGER_ACCOUNT, [row.pk])
        return _account_view(row)


# --- Fiscal years and periods ---------------------------------------------------------------------


def _period_views(caller: Caller, rows: Sequence[FiscalPeriod]) -> list[PeriodView]:
    waiting: defaultdict[uuid.UUID, list[FiscalPeriodReopenApproval]] = defaultdict(list)
    closed = {row.pk: row for row in rows if row.status != FiscalPeriodStatus.OPEN.value}
    for asked in FiscalPeriodReopenApproval.objects.filter(fiscal_period__in=closed, approved_at__isnull=True).order_by(
        "created_at"
    ):
        since = closed[asked.fiscal_period_id].soft_closed_at
        if since is None or asked.created_at >= since:
            waiting[asked.fiscal_period_id].append(asked)
    links = ("soft_closed_by_id", "close_requested_by_id", "hard_closed_by_id")
    people = colleagues(
        caller,
        [
            *(getattr(row, link) for row in rows for link in links),
            *(asked.requested_by_id for asks in waiting.values() for asked in asks),
        ],
    )
    return [PeriodView(row, row.facts().is_open(caller.now), waiting[row.pk], people) for row in rows]


def _year_views(caller: Caller, years: Sequence[FiscalYear]) -> list[YearView]:
    periods = _period_views(
        caller, list(FiscalPeriod.objects.filter(fiscal_year__in=years).order_by("starts_on", "number"))
    )
    return [YearView(year, [view for view in periods if view.row.fiscal_year_id == year.pk]) for year in years]


def list_years(user: AppUser, *, cursor: str | None, limit: int, now: datetime) -> PageOf[YearView]:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_LEDGER_VIEW)
        page = cursor_page(FiscalYear.objects.all(), YEARS, cursor=cursor, limit=limit)
        caller.disclose(FISCAL_YEAR, ids_of(page.items))
        return PageOf(_year_views(caller, page.items), page.next_cursor)


def get_year(user: AppUser, year_id: uuid.UUID, *, now: datetime, is_answer: bool = False) -> YearView:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_LEDGER_VIEW)
        row = find(FiscalYear.objects.all(), year_id, "Fiscal year")
        if not is_answer:
            caller.disclose(FISCAL_YEAR, [row.pk])
        return _year_views(caller, [row])[0]


def get_period(user: AppUser, period_id: uuid.UUID, *, now: datetime, is_answer: bool = False) -> PeriodView:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_LEDGER_VIEW)
        row = find(FiscalPeriod.objects.all(), period_id, "Fiscal period")
        if not is_answer:
            caller.disclose(FISCAL_PERIOD, [row.pk])
        return _period_views(caller, [row])[0]


def get_reopen_request(user: AppUser, request_id: uuid.UUID, *, now: datetime, is_answer: bool = False) -> ReopenView:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_LEDGER_VIEW)
        row = find(FiscalPeriodReopenApproval.objects.all(), request_id, "Request to open a period again")
        if not is_answer:
            caller.disclose(FISCAL_PERIOD, [row.fiscal_period_id])
        return ReopenView(row, colleagues(caller, [row.requested_by_id, row.approved_by_id]))


# --- Vouchers and entries -------------------------------------------------------------------------


_ENTRY_LINES = Prefetch("lines", JournalLine.objects.select_related("account").order_by("position"))
_VOUCHER_LINES = Prefetch("lines", ManualJournalVoucherLine.objects.select_related("account").order_by("position"))


def _line_views(rows: Iterable[JournalLine] | Iterable[ManualJournalVoucherLine]) -> list[LineView]:
    return [LineView(row.account, row.facts()) for row in rows]


def _voucher_views(caller: Caller, rows: Sequence[ManualJournalVoucher]) -> list[VoucherView]:
    people = colleagues(
        caller,
        [person for row in rows for person in (row.prepared_by_id, row.approved_by_id, row.cancelled_by_id)],
    )
    posted = dict(JournalBatch.objects.filter(voucher__in=rows).values_list("voucher_id", "pk"))
    undone = {
        batch.pk: _line_views(batch.lines.all())
        for batch in JournalBatch.objects.filter(
            pk__in={row.reverses_batch_id for row in rows if row.reverses_batch_id}
        ).prefetch_related(_ENTRY_LINES)
    }
    views = []
    for row in rows:
        if row.reverses_batch_id is None:
            lines = _line_views(row.lines.all())
        else:
            original = undone.get(row.reverses_batch_id, [])
            swapped = contra_lines(line.facts for line in original)
            lines = [LineView(line.account, facts) for line, facts in zip(original, swapped, strict=True)]
        views.append(VoucherView(row, lines, posted.get(row.pk), people))
    return views


def list_vouchers(
    user: AppUser,
    *,
    status: VoucherStatus | None,
    committee_id: uuid.UUID | None,
    cursor: str | None,
    limit: int,
    now: datetime,
) -> PageOf[VoucherView]:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_LEDGER_VIEW, committee_id=committee_id)
        rows = ManualJournalVoucher.objects.prefetch_related(_VOUCHER_LINES)
        if status is not None:
            rows = rows.filter(status=status.value)
        if committee_id is not None:
            rows = rows.filter(committee_id=committee_id)
        page = cursor_page(rows, VOUCHERS, cursor=cursor, limit=limit)
        caller.disclose(VOUCHER, ids_of(page.items))
        return PageOf(_voucher_views(caller, page.items), page.next_cursor)


def get_voucher(user: AppUser, voucher_id: uuid.UUID, *, now: datetime, is_answer: bool = False) -> VoucherView:
    with reading(user, now) as caller:
        row = find(ManualJournalVoucher.objects.prefetch_related(_VOUCHER_LINES), voucher_id, "Voucher")
        caller.authorize(Action.FINANCE_LEDGER_VIEW, committee_id=row.committee_id, sealed=row.is_safeguarding_sealed)
        if not is_answer:
            caller.disclose(VOUCHER, [row.pk])
        return _voucher_views(caller, [row])[0]


def _open_periods() -> list[Period]:
    return [row.facts() for row in FiscalPeriod.objects.filter(status=FiscalPeriodStatus.OPEN.value)]


def _batch_views(caller: Caller, rows: Sequence[JournalBatch]) -> list[BatchView]:
    people = colleagues(caller, [row.posted_by_id for row in rows])
    undone = dict(JournalBatch.objects.filter(reverses_batch__in=rows).values_list("reverses_batch_id", "pk"))
    asked = dict(
        ManualJournalVoucher.objects.filter(
            reverses_batch__in=rows, status=VoucherStatus.PENDING_APPROVAL.value
        ).values_list("reverses_batch_id", "pk")
    )
    records, held = records_behind(caller, rows), _open_periods()
    views = []
    for row in rows:
        refusal, slot = why_not_reversible(row, is_reversed=row.pk in undone, record=records.get(row.pk)), None
        if refusal is None:
            try:
                slot = rules.contra_slot(held, journal.slot_of(row), caller.now)
            except PeriodClosedError as error:
                refusal = error.message
        lines = _line_views(row.lines.all())
        views.append(BatchView(row, lines, undone.get(row.pk), asked.get(row.pk), slot, refusal, people))
    return views


def list_batches(
    user: AppUser,
    *,
    fiscal_period_id: uuid.UUID | None,
    committee_id: uuid.UUID | None,
    cursor: str | None,
    limit: int,
    now: datetime,
) -> PageOf[BatchView]:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_LEDGER_VIEW, committee_id=committee_id)
        rows = JournalBatch.objects.select_related("fiscal_period").prefetch_related(_ENTRY_LINES)
        if fiscal_period_id is not None:
            rows = rows.filter(fiscal_period_id=fiscal_period_id)
        if committee_id is not None:
            rows = rows.filter(committee_id=committee_id)
        page = cursor_page(rows, BATCHES, cursor=cursor, limit=limit)
        caller.disclose(JOURNAL_ENTRY, ids_of(page.items))
        return PageOf(_batch_views(caller, page.items), page.next_cursor)


def get_batch(user: AppUser, batch_id: uuid.UUID, *, now: datetime) -> BatchView:
    with reading(user, now) as caller:
        rows = JournalBatch.objects.select_related("fiscal_period").prefetch_related(_ENTRY_LINES)
        row = find(rows, batch_id, "Entry")
        caller.authorize(Action.FINANCE_LEDGER_VIEW, committee_id=row.committee_id, sealed=row.is_safeguarding_sealed)
        caller.disclose(JOURNAL_ENTRY, [row.pk])
        return _batch_views(caller, [row])[0]


# --- Trial balance --------------------------------------------------------------------------------


def trial_balance(user: AppUser, *, as_of: date, now: datetime) -> TrialBalance:
    """What was posted to each account up to and on this day, as far as the caller may see it. Every entry balances by
    itself, so the accounts add up without the ones that are kept from them."""
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_LEDGER_VIEW)
        totals = (
            JournalLine.objects.filter(batch__accounting_date__lte=as_of)
            .values("account_id", "currency")
            .annotate(
                debit=Sum("debit_minor"),
                credit=Sum("credit_minor"),
                functional_debit=Sum("functional_debit_minor"),
                functional_credit=Sum("functional_credit_minor"),
            )
            .order_by("account__code", "currency")
        )
        accounts = ChartOfAccount.objects.in_bulk()
        rows = [
            BalanceRow(
                accounts[row["account_id"]],
                row["currency"],
                int(row["debit"]),
                int(row["credit"]),
                int(row["functional_debit"]),
                int(row["functional_credit"]),
            )
            for row in totals
        ]
        return TrialBalance(as_of, rows, leaves_out_sealed=not caller.is_cleared())

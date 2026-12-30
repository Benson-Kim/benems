from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime

from apps.finance.api import ledger_schemas as s
from apps.finance.api.presenters import person, someone
from apps.finance.domain.fx import FUNCTIONAL_CURRENCY
from apps.finance.domain.ledger import (
    AccountCategory,
    FunctionalExpenseClass,
    JournalSourceKind,
    NetAssetClass,
    NormalBalance,
    VoucherStatus,
)
from apps.finance.domain.periods import FiscalPeriodStatus
from apps.finance.models import FiscalPeriodReopenApproval
from apps.finance.selectors.ledger import (
    AccountView,
    BatchView,
    LineView,
    People,
    PeriodView,
    ReopenView,
    TrialBalance,
    VoucherView,
    YearView,
)
from apps.platform.domain.money import Currency


def account(view: AccountView) -> s.AccountResponse:
    row = view.row
    return s.AccountResponse(
        id=row.pk,
        version=row.version,
        code=row.code,
        name=row.name,
        account_type=AccountCategory(row.account_type),
        normal_balance=NormalBalance(row.normal_balance),
        parent_id=row.parent_id,
        net_asset_class=NetAssetClass(row.net_asset_class),
        functional_expense_class=FunctionalExpenseClass(row.functional_expense_class),
        currency_lock=Currency(row.currency_lock) if row.currency_lock else None,
        is_posting_allowed=row.is_posting_allowed,
        is_system_control=row.is_system_control,
        posting_refusal=view.posting_refusal,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _reopening(row: FiscalPeriodReopenApproval, people: People) -> s.PeriodReopenResponse:
    return s.PeriodReopenResponse(
        id=row.pk,
        version=row.version,
        fiscal_period_id=row.fiscal_period_id,
        reason=row.reason,
        hours=row.hours,
        requested_by=person(people, row.requested_by_id),
        requested_at=row.created_at,
        approved_by=someone(people, row.approved_by_id),
        approved_at=row.approved_at,
        expires_at=row.expires_at,
    )


def reopening(view: ReopenView) -> s.PeriodReopenResponse:
    return _reopening(view.row, view.people)


def _step(people: People, by: uuid.UUID | None, at: datetime | None) -> s.PeriodStep | None:
    return s.PeriodStep(by=person(people, by), at=at) if by is not None and at is not None else None


def period(view: PeriodView) -> s.FiscalPeriodResponse:
    row, people = view.row, view.people
    return s.FiscalPeriodResponse(
        id=row.pk,
        version=row.version,
        fiscal_year_id=row.fiscal_year_id,
        number=row.number,
        starts_on=row.starts_on,
        ends_on=row.ends_on,
        status=FiscalPeriodStatus(row.status),
        takes_entries=view.takes_entries,
        soft_closed=_step(people, row.soft_closed_by_id, row.soft_closed_at),
        close_requested=_step(people, row.close_requested_by_id, row.close_requested_at),
        hard_closed=_step(people, row.hard_closed_by_id, row.hard_closed_at),
        reopen_expires_at=row.reopen_expires_at,
        reopen_requests=[_reopening(asked, people) for asked in view.reopen_requests],
    )


def year(view: YearView) -> s.FiscalYearResponse:
    row = view.row
    return s.FiscalYearResponse(
        id=row.pk,
        version=row.version,
        name=row.name,
        starts_on=row.starts_on,
        ends_on=row.ends_on,
        periods=[period(one) for one in view.periods],
    )


def _lines(lines: Sequence[LineView]) -> list[s.LineResponse]:
    return [
        s.LineResponse(
            account_id=line.account.pk,
            account_code=line.account.code,
            account_name=line.account.name,
            currency=line.facts.currency,
            debit_minor=line.facts.debit_minor,
            credit_minor=line.facts.credit_minor,
        )
        for line in lines
    ]


def voucher(view: VoucherView) -> s.VoucherResponse:
    row, people = view.row, view.people
    return s.VoucherResponse(
        id=row.pk,
        version=row.version,
        description=row.description,
        status=VoucherStatus(row.status),
        fiscal_period_id=row.fiscal_period_id,
        accounting_date=row.accounting_date,
        committee_id=row.committee_id,
        is_safeguarding_sealed=row.is_safeguarding_sealed,
        reverses_batch_id=row.reverses_batch_id,
        batch_id=view.batch_id,
        lines=_lines(view.lines),
        prepared_by=person(people, row.prepared_by_id),
        prepared_at=row.created_at,
        submitted_at=row.submitted_at,
        approved_by=someone(people, row.approved_by_id),
        approved_at=row.approved_at,
        cancelled_by=someone(people, row.cancelled_by_id),
        cancelled_at=row.cancelled_at,
        cancel_reason=row.cancel_reason,
    )


def batch(view: BatchView) -> s.BatchResponse:
    row, target = view.row, view.reversal
    return s.BatchResponse(
        id=row.pk,
        source_kind=JournalSourceKind(row.source_kind),
        description=row.description,
        fiscal_period_id=row.fiscal_period_id,
        accounting_date=row.accounting_date,
        committee_id=row.committee_id,
        is_safeguarding_sealed=row.is_safeguarding_sealed,
        voucher_id=row.voucher_id,
        reverses_batch_id=row.reverses_batch_id,
        reversed_by_batch_id=view.reversed_by_id,
        reversal_voucher_id=view.reversal_voucher_id,
        reversal_target=s.ReversalTarget(
            fiscal_period_id=target.period.id,
            period_number=target.period.number,
            period_starts_on=target.period.starts_on,
            period_ends_on=target.period.ends_on,
            accounting_date=target.day,
        )
        if target is not None
        else None,
        reversal_refusal=view.refusal,
        posted_by=person(view.people, row.posted_by_id),
        posted_at=row.posted_at,
        lines=[
            s.PostedLineResponse(
                **shown.model_dump(),
                functional_debit_minor=line.facts.functional_debit_minor,
                functional_credit_minor=line.facts.functional_credit_minor,
                fx_rate_scaled=line.facts.fx_rate_scaled,
            )
            for shown, line in zip(_lines(view.lines), view.lines, strict=True)
        ],
    )


def trial_balance(found: TrialBalance) -> s.TrialBalanceResponse:
    return s.TrialBalanceResponse(
        as_of=found.as_of,
        functional_currency=FUNCTIONAL_CURRENCY,
        rows=[
            s.TrialBalanceRow(
                account_id=row.account.pk,
                account_code=row.account.code,
                account_name=row.account.name,
                account_type=AccountCategory(row.account.account_type),
                normal_balance=NormalBalance(row.account.normal_balance),
                currency=Currency(row.currency),
                debit_minor=str(row.debit_minor),
                credit_minor=str(row.credit_minor),
                functional_debit_minor=str(row.functional_debit_minor),
                functional_credit_minor=str(row.functional_credit_minor),
            )
            for row in found.rows
        ],
        functional_debit_minor=str(sum(row.functional_debit_minor for row in found.rows)),
        functional_credit_minor=str(sum(row.functional_credit_minor for row in found.rows)),
        leaves_out_sealed=found.leaves_out_sealed,
    )

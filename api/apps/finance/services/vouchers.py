"""Entries people write by hand: prepared by one person and posted once another approves.

Undoing an entry goes the same way. What came from a fund pool or an event record is corrected there instead, or the
pool and the ledger would tell two stories about the same money.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from apps.finance.domain import ledger, periods
from apps.finance.domain.ledger import JournalSourceKind, VoucherStatus
from apps.finance.domain.periods import Period, Slot
from apps.finance.models import (
    ChartOfAccount,
    FiscalPeriod,
    JournalBatch,
    ManualJournalVoucher,
    ManualJournalVoucherLine,
)
from apps.finance.services import journal
from apps.finance.services.context import (
    JOURNAL_ENTRY,
    VOUCHER,
    Caller,
    find,
    lock_for_ledger,
    save_or_explain,
    writing,
)
from apps.identity.domain.policy import Action, PolicyDecision, has_role_for
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser, ScopeNode
from apps.identity.services.authorization import load_actor
from apps.identity.services.custody import require_independent, require_still_trusted
from apps.platform.domain.days import day_text
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.domain.money import Currency
from apps.platform.records import VersionGuard

WHAT = "Voucher"
ALREADY_ASKED = ConflictError("Someone has already asked to reverse this entry.")


@dataclass(frozen=True, slots=True)
class DraftLine:
    account_id: uuid.UUID
    currency: Currency
    debit_minor: int
    credit_minor: int


@dataclass(frozen=True, slots=True)
class VoucherDetails:
    description: str
    fiscal_period_id: uuid.UUID
    accounting_date: date
    lines: Sequence[DraftLine]
    committee_id: uuid.UUID | None = None
    is_safeguarding_sealed: bool = False


def _find_period(period_id: uuid.UUID) -> Period:
    return find(FiscalPeriod.objects.all(), period_id, "Fiscal period").facts()


def _check_day(period_id: uuid.UUID, day: date) -> None:
    period = _find_period(period_id)
    if not period.covers(day):
        raise ValidationError(
            f"Choose a date from {day_text(period.starts_on)} to {day_text(period.ends_on)}, which this period covers."
        )


def _scope_kind(committee_id: uuid.UUID | None) -> str | None:
    if committee_id is None:
        return None
    if not ScopeNode.objects.filter(pk=committee_id, kind=ScopeType.COMMITTEE.value).exists():
        raise NotFoundError("Committee not found.")
    return ScopeType.COMMITTEE.value


def _write_lines(voucher: ManualJournalVoucher, lines: Sequence[DraftLine]) -> None:
    accounts = {row.pk: row for row in ChartOfAccount.objects.filter(pk__in={line.account_id for line in lines})}
    for line in lines:
        account = accounts.get(line.account_id)
        if account is None:
            raise NotFoundError("Account not found.")
        if account.is_system_control:
            raise ConflictError(f"Account {account.code} changes only when money moves in a fund pool.")
        if account.currency_lock not in {"", line.currency}:
            raise ConflictError(f"Account {account.code} holds {account.currency_lock} only.")
    ManualJournalVoucherLine.objects.filter(voucher=voucher).delete()
    ManualJournalVoucherLine.objects.bulk_create(
        ManualJournalVoucherLine(
            voucher=voucher,
            position=position,
            account=accounts[line.account_id],
            currency=line.currency.value,
            debit_minor=line.debit_minor,
            credit_minor=line.credit_minor,
        )
        for position, line in enumerate(lines, start=1)
    )


def _lines_of(voucher: ManualJournalVoucher) -> list[ledger.Line]:
    return [line.facts() for line in voucher.lines.select_related("account").order_by("position")]


def _finish(
    caller: Caller,
    decision: PolicyDecision,
    step: str,
    voucher: ManualJournalVoucher,
    metadata: Mapping[str, Any] | None = None,
    *,
    was_sealed: bool = False,
) -> None:
    """``was_sealed``: the event that takes a seal off is itself about a safeguarding matter."""
    sealed = was_sealed or voucher.is_safeguarding_sealed
    caller.finish(decision, f"finance.voucher.{step}", VOUCHER, voucher.pk, metadata or {}, sealed=sealed)


def create_voucher(user: AppUser, details: VoucherDetails, *, now: datetime) -> ManualJournalVoucher:
    """A draft need not balance yet: that is asked when it is submitted."""
    with writing(user, now) as caller:
        decision = caller.authorize(Action.FINANCE_LEDGER_KEEP, sealed=details.is_safeguarding_sealed)
        with caller.elevated():
            _check_day(details.fiscal_period_id, details.accounting_date)
            voucher = ManualJournalVoucher.objects.create(
                description=details.description.strip(),
                fiscal_period_id=details.fiscal_period_id,
                accounting_date=details.accounting_date,
                committee_id=details.committee_id,
                committee_scope_kind=_scope_kind(details.committee_id),
                is_safeguarding_sealed=details.is_safeguarding_sealed,
                prepared_by=user,
                created_at=now,
                updated_at=now,
            )
            _write_lines(voucher, details.lines)
        _finish(caller, decision, "create", voucher, {"lines": len(details.lines)})
        return voucher


@dataclass(frozen=True, slots=True)
class SeenIn:
    """The period and day somebody was shown before approving."""

    fiscal_period_id: uuid.UUID
    accounting_date: date


def _held(caller: Caller, voucher_id: uuid.UUID, expected: VersionGuard) -> ManualJournalVoucher:
    voucher = lock_for_ledger(caller, ManualJournalVoucher, voucher_id, WHAT)
    expected.check(voucher.version)
    return voucher


def _require_preparer(user: AppUser, voucher: ManualJournalVoucher) -> None:
    """Whoever writes any of it could otherwise approve their own words."""
    if voucher.prepared_by_id != user.pk:
        raise PermissionDeniedError("Only the person who prepared this voucher can change or submit it.")


def update_voucher(
    user: AppUser,
    voucher_id: uuid.UUID,
    changes: Mapping[str, Any],
    *,
    lines: Sequence[DraftLine] | None,
    expected: VersionGuard,
    now: datetime,
) -> ManualJournalVoucher:
    """``changes`` holds only the fields to change; ``lines`` replaces every line, or is None to keep them."""
    with writing(user, now) as caller:
        seen = find(ManualJournalVoucher.objects.all(), voucher_id, WHAT)
        sealed = seen.is_safeguarding_sealed or bool(changes.get("is_safeguarding_sealed"))
        decision = caller.authorize(Action.FINANCE_LEDGER_KEEP, sealed=sealed)
        voucher = _held(caller, voucher_id, expected)
        _require_preparer(user, voucher)
        voucher.require(VoucherStatus.DRAFT)
        values = dict(changes)
        with caller.elevated():
            if "committee_id" in values:
                values["committee_scope_kind"] = _scope_kind(values["committee_id"])
            changed = list(voucher.apply(values))
            if voucher.fiscal_period_id is not None and voucher.accounting_date is not None:
                _check_day(voucher.fiscal_period_id, voucher.accounting_date)
            if lines is not None:
                _write_lines(voucher, lines)
            if changed or lines is not None:
                voucher.save_revision(changed, now)
        if lines is not None:
            changed.append("lines")
        _finish(caller, decision, "update", voucher, {"fields": sorted(changed)}, was_sealed=sealed)
        return voucher


def _own_slot(voucher: ManualJournalVoucher, held: Sequence[Period]) -> Slot:
    if voucher.fiscal_period_id is None or voucher.accounting_date is None:
        raise ValueError("A reversal has no period of its own.")
    period = next((one for one in held if one.id == voucher.fiscal_period_id), None)
    if period is None:
        raise NotFoundError("Fiscal period not found.")
    return Slot(period, voucher.accounting_date)


def _kind(voucher: ManualJournalVoucher) -> JournalSourceKind:
    return (
        JournalSourceKind.SAFEGUARDING_VOUCHER if voucher.is_safeguarding_sealed else JournalSourceKind.MANUAL_VOUCHER
    )


def submit_voucher(
    user: AppUser, voucher_id: uuid.UUID, *, expected: VersionGuard, now: datetime
) -> ManualJournalVoucher:
    with writing(user, now) as caller:
        seen = find(ManualJournalVoucher.objects.all(), voucher_id, WHAT)
        decision = caller.authorize(Action.FINANCE_LEDGER_KEEP, sealed=seen.is_safeguarding_sealed)
        voucher = _held(caller, voucher_id, expected)
        _require_preparer(user, voucher)
        voucher.require(VoucherStatus.DRAFT)
        with caller.elevated():
            lines = _lines_of(voucher)
            ledger.check_amounts_balance(lines)
            slot = _own_slot(voucher, [_find_period(voucher.fiscal_period_id)] if voucher.fiscal_period_id else [])
            periods.check_admits(slot.period, _kind(voucher), slot.day, now)
            journal.accounts_for(journal.value(lines, slot.day))
            voucher.submit(now)
        _finish(caller, decision, "submit", voucher)
        return voucher


def cancel_voucher(
    user: AppUser, voucher_id: uuid.UUID, reason: str, *, expected: VersionGuard, now: datetime
) -> ManualJournalVoucher:
    """Whoever may prepare or approve vouchers can stop one that is not posted: that changes nothing in the ledger."""
    with writing(user, now) as caller:
        seen = find(ManualJournalVoucher.objects.all(), voucher_id, WHAT)
        approves = has_role_for(load_actor(user), Action.FINANCE_LEDGER_APPROVE, now)
        decision = caller.authorize(
            Action.FINANCE_LEDGER_APPROVE if approves else Action.FINANCE_LEDGER_KEEP,
            sealed=seen.is_safeguarding_sealed,
        )
        voucher = _held(caller, voucher_id, expected)
        with caller.elevated():
            voucher.cancel(user, reason.strip(), now)
        _finish(caller, decision, "cancel", voucher)
        return voucher


def approve_voucher(
    user: AppUser, voucher_id: uuid.UUID, *, expected: VersionGuard, now: datetime, seen_in: SeenIn | None = None
) -> ManualJournalVoucher:
    """Posts it to the ledger, for good. A voucher that undoes an entry has no date of its own, so ``seen_in`` says
    where the approver was shown it would be counted."""

    def preparer() -> list[uuid.UUID]:
        return [find(ManualJournalVoucher.objects.all(), voucher_id, WHAT).prepared_by_id]

    with writing(user, now, people=preparer) as caller:
        seen = find(ManualJournalVoucher.objects.all(), voucher_id, WHAT)
        decision = caller.authorize(
            Action.FINANCE_LEDGER_APPROVE, disallow=[seen.prepared_by_id], sealed=seen.is_safeguarding_sealed
        )
        voucher = _held(caller, voucher_id, expected)
        voucher.require(VoucherStatus.PENDING_APPROVAL)
        prepared_by = caller.colleague(voucher.prepared_by_id)
        require_still_trusted(prepared_by)
        require_independent(user, Action.FINANCE_LEDGER_APPROVE, prepared_by, Action.FINANCE_LEDGER_KEEP, now=now)
        batch = _post(caller, voucher, seen_in)
        named = {"entry_id": str(batch.pk), "prepared_by": str(voucher.prepared_by_id)}
        _finish(caller, decision, "approve", voucher, named)
        return voucher


def _post(caller: Caller, voucher: ManualJournalVoucher, seen_in: SeenIn | None) -> JournalBatch:
    user, now = caller.user, caller.now
    with caller.elevated():
        if voucher.reverses_batch is not None:
            original = voucher.reverses_batch
            held = journal.hold_open_periods(original.fiscal_period_id)
            slot = periods.contra_slot(held, journal.slot_of(original), now)
            if seen_in != SeenIn(slot.period.id, slot.day):
                raise ConflictError(
                    f"Undoing this entry is counted on {day_text(slot.day)}, in period {slot.period.number}, and not "
                    "where you were shown. Look at it again before you approve it."
                )
            entry = journal.contra_entry(original, description=voucher.description, voucher_id=voucher.pk)
        else:
            held = journal.hold_open_periods(*([voucher.fiscal_period_id] if voucher.fiscal_period_id else []))
            slot = _own_slot(voucher, held)
            entry = journal.Entry(
                _kind(voucher),
                voucher.description,
                journal.value(_lines_of(voucher), slot.day),
                voucher_id=voucher.pk,
                committee_id=voucher.committee_id,
                committee_scope_kind=voucher.committee_scope_kind,
                is_sealed=voucher.is_safeguarding_sealed,
            )
        voucher.approve(user, now)
        posted: list[JournalBatch] = []
        save_or_explain(
            lambda: posted.append(journal.post(entry, slot, by=user, now=now)),
            {"reverses_batch_id": ConflictError("This entry has already been reversed.")},
        )
        return posted[0]


# --- Undoing an entry -----------------------------------------------------------------------------


def records_behind(caller: Caller, batches: Sequence[JournalBatch]) -> dict[uuid.UUID, str]:
    """The day and event of the record that each of these entries follows or takes back, for those that do. Read as
    the system, because who reads the ledger may have no part in the event."""
    followers = {
        # Only an entry for a record is undone without a voucher.
        row.pk: row.reverses_batch_id or row.pk
        for row in batches
        if row.source_kind == JournalSourceKind.EVENT_RECORD
        or (row.reverses_batch_id is not None and row.voucher_id is None)
    }
    if not followers:
        return {}
    with caller.elevated():
        found = {
            pk: (day or first_day, event_id or first_event_id)
            for pk, day, event_id, first_day, first_event_id in JournalBatch.objects.filter(
                pk__in=followers.values()
            ).values_list(
                "pk",
                "source_financial_record__occurred_on",
                "source_financial_record__event_id",
                "origin_batch__source_financial_record__occurred_on",
                "origin_batch__source_financial_record__event_id",
            )
        }
        names = dict(
            ScopeNode.objects.filter(pk__in={event_id for _, event_id in found.values()}).values_list("pk", "name")
        )
    behind = {pk: f"{day_text(day)} on {names[event_id]}" for pk, (day, event_id) in found.items()}
    return {pk: behind[followed] for pk, followed in followers.items()}


def why_not_reversible(batch: JournalBatch, *, is_reversed: bool, record: str | None) -> str | None:
    """``record``: which event record it follows, as ``records_behind`` names it. Worded as facts, because people who
    can only read the ledger see them too."""
    if batch.source_movement_id is not None:
        return "This entry follows money in a fund pool. It is corrected with another movement of that pool."
    if record is not None:
        return f"This entry follows the event record of {record}. It is corrected in that record."
    if batch.reverses_batch_id is not None:
        return "This entry already undoes another. The first one can be entered again with a new voucher."
    return "This entry has already been reversed." if is_reversed else None


def request_reversal(user: AppUser, batch_id: uuid.UUID, reason: str, *, now: datetime) -> ManualJournalVoucher:
    """Asks for an entry to be undone. Nothing is posted until another person approves the voucher."""
    with writing(user, now) as caller:
        batch = find(JournalBatch.objects.all(), batch_id, "Entry")
        decision = caller.authorize(Action.FINANCE_LEDGER_KEEP, sealed=batch.is_safeguarding_sealed)
        with caller.elevated():
            refusal = why_not_reversible(
                batch,
                is_reversed=JournalBatch.objects.filter(reverses_batch=batch).exists(),
                record=records_behind(caller, [batch]).get(batch.pk),
            )
            if refusal is not None:
                raise ConflictError(refusal)
            voucher = ManualJournalVoucher(
                description=reason.strip(),
                reverses_batch=batch,
                status=VoucherStatus.PENDING_APPROVAL.value,
                submitted_at=now,
                committee_id=batch.committee_id,
                committee_scope_kind=batch.committee_scope_kind,
                is_safeguarding_sealed=batch.is_safeguarding_sealed,
                prepared_by=user,
                created_at=now,
                updated_at=now,
            )
            save_or_explain(
                lambda: voucher.save(force_insert=True), {"finance_voucher_one_reversal_per_entry": ALREADY_ASKED}
            )
        caller.disclose(JOURNAL_ENTRY, [batch.pk])
        _finish(caller, decision, "request_reversal", voucher, {"entry_id": str(batch.pk)})
        return voucher

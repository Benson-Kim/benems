"""Expenses and income on an event, each with its receipt."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from apps.finance.adapters import Gateways
from apps.finance.domain import rules
from apps.finance.domain.enums import RecordKind
from apps.finance.domain.errors import DuplicateReferenceError, ReceiptInUseError
from apps.finance.models import FinancialRecord
from apps.finance.services import journal
from apps.finance.services.context import (
    RECORD,
    Caller,
    amount_change,
    find,
    hold_event,
    hold_line,
    lock,
    require_unmoved,
    save_or_explain,
    writing,
)
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError
from apps.platform.domain.money import Currency
from apps.platform.records import VersionGuard

WHAT = "Financial record"


def _refusals() -> dict[str, ConflictError]:
    return {
        "finance_record_unique_ref_per_event": DuplicateReferenceError(),
        "finance_record_unique_receipt": ReceiptInUseError(),
    }


@dataclass(frozen=True, slots=True)
class RecordDetails:
    kind: RecordKind
    description: str
    counterparty: str
    reference: str
    currency: Currency
    amount_minor: int
    occurred_on: date
    budget_line_id: uuid.UUID | None = None
    receipt_document_id: uuid.UUID | None = None


def _line_currency(caller: Caller, line_id: uuid.UUID | None, event_id: uuid.UUID) -> Currency | None:
    return Currency(hold_line(caller, line_id, event_id).currency) if line_id is not None else None


def create_record(user: AppUser, event_id: uuid.UUID, details: RecordDetails, *, now: datetime) -> FinancialRecord:
    rules.check_amount(details.amount_minor)
    rules.check_occurred_on(details.occurred_on, now)
    rules.check_line_use(details.kind, has_line=details.budget_line_id is not None)
    with writing(user, now) as caller:
        decision = caller.authorize(Action.BUDGET_EDIT, event_id=event_id)
        hold_event(event_id)
        record_id = uuid.uuid4()
        if details.receipt_document_id is not None:
            Gateways.receipts.attach(details.receipt_document_id, record_id, event_id)
        rules.settle_currency(
            details.currency,
            requested=details.currency,
            line=_line_currency(caller, details.budget_line_id, event_id),
            amount_sent=True,
        )
        record = FinancialRecord(
            id=record_id,
            event_id=event_id,
            budget_line_id=details.budget_line_id,
            kind=details.kind.value,
            description=details.description.strip(),
            counterparty=details.counterparty.strip(),
            reference=details.reference.strip(),
            currency=details.currency.value,
            amount_minor=details.amount_minor,
            occurred_on=details.occurred_on,
            receipt_document_id=details.receipt_document_id,
            created_by=user,
            created_at=now,
            updated_at=now,
        )
        save_or_explain(lambda: record.save(force_insert=True), _refusals())
        journal.count_record(caller, record, journal.COUNTED_FIELDS)
        caller.finish(
            decision,
            "finance.record.create",
            RECORD,
            record.pk,
            {
                "event_id": str(event_id),
                "has_receipt": record.receipt_document_id is not None,
                "amount_minor": record.amount_minor,
                "currency": record.currency,
            },
        )
        return record


def update_record(
    user: AppUser, record_id: uuid.UUID, changes: Mapping[str, Any], *, expected: VersionGuard, now: datetime
) -> FinancialRecord:
    """``changes`` holds only the fields to change. A receipt can be replaced but not taken away."""
    with writing(user, now) as caller:
        seen = find(FinancialRecord.objects.all(), record_id, WHAT)
        event_id = seen.event_id
        decision = caller.authorize(Action.BUDGET_EDIT, event_id=event_id)
        hold_event(event_id)
        receipt_id = changes.get("receipt_document_id")
        if receipt_id is not None:
            Gateways.receipts.attach(receipt_id, record_id, event_id)
        line_id = changes.get("budget_line_id", seen.budget_line_id)
        line_currency = _line_currency(caller, line_id, event_id)
        record = lock(FinancialRecord, record_id, WHAT)
        expected.check(record.version)
        require_unmoved(seen, record, "budget_line_id")
        record.require_active()
        if "amount_minor" in changes:
            rules.check_amount(changes["amount_minor"])
        if "occurred_on" in changes:
            rules.check_occurred_on(changes["occurred_on"], now)
        rules.check_line_use(RecordKind(changes.get("kind", record.kind)), has_line=line_id is not None)
        currency = rules.settle_currency(
            Currency(record.currency),
            requested=changes.get("currency"),
            line=line_currency,
            amount_sent="amount_minor" in changes,
        )
        before = (record.currency, record.amount_minor)
        changed = record.apply({**changes, "currency": currency.value})
        if changed:
            save_or_explain(lambda: record.save_revision(changed, now), _refusals())
            journal.count_record(caller, record, changed)
        caller.finish(
            decision,
            "finance.record.update",
            RECORD,
            record.pk,
            {
                "event_id": str(event_id),
                "fields": sorted(changed),
                **amount_change(before, (record.currency, record.amount_minor)),
            },
        )
        return record


def archive_record(
    user: AppUser, record_id: uuid.UUID, reason: str, *, expected: VersionGuard, now: datetime
) -> FinancialRecord:
    with writing(user, now) as caller:
        event_id = find(FinancialRecord.objects.all(), record_id, WHAT).event_id
        decision = caller.authorize(Action.BUDGET_EDIT, event_id=event_id)
        hold_event(event_id, to_change=False)
        record = lock(FinancialRecord, record_id, WHAT)
        expected.check(record.version)
        record.archive(user, reason, now)
        journal.count_record(caller, record, ["archived_at"])
        caller.finish(decision, "finance.record.archive", RECORD, record.pk, {"event_id": str(event_id)})
        return record


def restore_record(user: AppUser, record_id: uuid.UUID, *, expected: VersionGuard, now: datetime) -> FinancialRecord:
    with writing(user, now) as caller:
        seen = find(FinancialRecord.objects.all(), record_id, WHAT)
        event_id = seen.event_id
        decision = caller.authorize(Action.BUDGET_EDIT, event_id=event_id)
        hold_event(event_id)
        if seen.budget_line_id is not None:
            hold_line(caller, seen.budget_line_id, event_id)
        record = lock(FinancialRecord, record_id, WHAT)
        expected.check(record.version)
        require_unmoved(seen, record, "budget_line_id")
        save_or_explain(lambda: record.restore(now), _refusals())
        journal.count_record(caller, record, ["archived_at"])
        caller.finish(decision, "finance.record.restore", RECORD, record.pk, {"event_id": str(event_id)})
        return record

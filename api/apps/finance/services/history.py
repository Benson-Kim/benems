"""Counts money in the ledger that was recorded before the ledger existed."""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime

from django.db import connection, transaction
from django.db.models import Exists, OuterRef

from apps.finance.domain.rules import local_day
from apps.finance.locks import Step, before_locking
from apps.finance.models import FinancialRecord, FundMovement, JournalBatch
from apps.finance.services import journal
from apps.identity.models import AppUser
from apps.platform.domain.errors import DomainError
from apps.platform.services.rls import SYSTEM_CONTEXT, ActorContext, rls_transaction

# Id of a row, and of whoever recorded it.
Waiting = list[tuple[uuid.UUID, uuid.UUID]]
# The day money moved, and the day it is counted on.
Counted = tuple[date, date]


def _as(person_id: uuid.UUID) -> ActorContext:
    """The server's rights, in the name of whoever recorded the money."""
    return ActorContext(actor_id=person_id, role="", scope_kind="self", scope_ref="", is_system=True)


def _uncounted_movements() -> Waiting:
    counted = JournalBatch.objects.filter(source_movement__transfer_group_id=OuterRef("transfer_group_id"))
    rows = FundMovement.objects.filter(~Exists(counted), fund_pool__isnull=False).order_by("recorded_at", "id")
    return list(rows.values_list("pk", "recorded_by_id"))


def _uncounted_records() -> Waiting:
    rows = FinancialRecord.objects.filter(journal_batch__isnull=True, archived_at__isnull=True)
    return list(rows.order_by("occurred_on", "id").values_list("pk", "created_by_id"))


def _count_movement(movement_id: uuid.UUID, now: datetime) -> Counted | None:
    movement = FundMovement.objects.select_related("fund_pool", "recorded_by").get(pk=movement_id)
    if JournalBatch.objects.filter(source_movement__transfer_group_id=movement.transfer_group_id).exists():
        return None
    moved_on = local_day(movement.recorded_at)
    batch = journal.movement_entry(movement, journal.hold_open_periods(), day=moved_on, now=now)
    return moved_on, batch.accounting_date


def _count_record(record_id: uuid.UUID, now: datetime) -> Counted | None:
    before_locking(Step.RECORD, [record_id])
    record = FinancialRecord.objects.select_for_update().get(pk=record_id)
    if record.archived_at is not None or JournalBatch.objects.filter(source_financial_record=record).exists():
        return None
    by = AppUser.objects.get(pk=record.created_by_id)
    journal.settle_record(record, journal.COUNTED_FIELDS, journal.hold_open_periods(), by=by, now=now)
    return record.occurred_on, JournalBatch.objects.get(source_financial_record=record).accounting_date


@dataclass(slots=True)
class Report:
    movements: int = 0
    records: int = 0
    # Posted, but on a later day than the money moved, because no period was open for its own.
    dated_later: int = 0
    # How many were left, by the code of the refusal.
    refused: Counter[str] = field(default_factory=Counter)

    def facts(self) -> dict[str, int | dict[str, int]]:
        return {
            "movements": self.movements,
            "records": self.records,
            "dated_later": self.dated_later,
            "refused": dict(self.refused),
        }


def _take_turns() -> None:
    """Two runs at once would find the same work, so each row waits for the other run and then looks again."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended('finance:ledger-history', 0))")
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def post_history(*, now: datetime) -> Report:
    """Post what has no entry yet, each in a transaction of its own, so one refusal leaves the rest in place and the
    work can be run again. Money from a time without an open period is counted in the first open one after it, unless
    that starts after today."""
    with rls_transaction(SYSTEM_CONTEXT):
        movements, records = _uncounted_movements(), _uncounted_records()
    report = Report()

    def count_each(waiting: Waiting, count: Callable[[uuid.UUID, datetime], Counted | None]) -> int:
        posted = 0
        for row_id, person_id in waiting:
            try:
                with transaction.atomic(), rls_transaction(_as(person_id)):
                    _take_turns()
                    counted = count(row_id, now)
            except DomainError as error:
                report.refused[error.code] += 1
                continue
            if counted is not None:
                own_day, day = counted
                posted += 1
                report.dated_later += day > own_day
        return posted

    report.movements = count_each(movements, _count_movement)
    report.records = count_each(records, _count_record)
    return report

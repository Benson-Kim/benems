"""Counts money in the ledger that was recorded before the ledger existed."""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Callable
from datetime import datetime

from django.db import connection, transaction
from django.db.models import Exists, OuterRef

from apps.finance.domain.rules import local_day
from apps.finance.locks import Step, before_locking
from apps.finance.models import FinancialRecord, FundMovement, JournalBatch
from apps.finance.services import journal
from apps.identity.models import AppUser
from apps.platform.domain.errors import DomainError
from apps.platform.services.rls import SYSTEM_CONTEXT, ActorContext, rls_transaction


def _as(person_id: uuid.UUID) -> ActorContext:
    """The server's rights, in the name of whoever recorded the money."""
    return ActorContext(actor_id=person_id, role="", scope_kind="self", scope_ref="", is_system=True)


def _uncounted_movements() -> list[tuple[uuid.UUID, uuid.UUID]]:
    counted = JournalBatch.objects.filter(source_movement__transfer_group_id=OuterRef("transfer_group_id"))
    rows = FundMovement.objects.filter(~Exists(counted), fund_pool__isnull=False).order_by("recorded_at", "id")
    return list(rows.values_list("pk", "recorded_by_id"))


def _uncounted_records() -> list[tuple[uuid.UUID, uuid.UUID]]:
    rows = FinancialRecord.objects.filter(journal_batch__isnull=True, archived_at__isnull=True)
    return list(rows.order_by("occurred_on", "id").values_list("pk", "created_by_id"))


def _count_movement(movement_id: uuid.UUID, now: datetime) -> bool:
    movement = FundMovement.objects.select_related("fund_pool", "recorded_by").get(pk=movement_id)
    held = journal.hold_open_periods()
    # Someone may have run this at the same moment. The period is shared, so look again only now.
    if JournalBatch.objects.filter(source_movement__transfer_group_id=movement.transfer_group_id).exists():
        return False
    journal.movement_entry(movement, held, day=local_day(movement.recorded_at), now=now)
    return True


def _count_record(record_id: uuid.UUID, now: datetime) -> bool:
    before_locking(Step.RECORD, [record_id])
    record = FinancialRecord.objects.select_for_update().get(pk=record_id)
    if record.archived_at is not None or JournalBatch.objects.filter(source_financial_record=record).exists():
        return False
    by = AppUser.objects.get(pk=record.created_by_id)
    journal.settle_record(record, journal.COUNTED_FIELDS, journal.hold_open_periods(), by=by, now=now)
    return True


def post_history(*, now: datetime) -> dict[str, int]:
    """Post what has no entry yet, each in a transaction of its own, so one refusal leaves the rest in place and the
    work can be run again. Money from a time without an open period is counted in the first open one after it."""
    with rls_transaction(SYSTEM_CONTEXT):
        movements, records = _uncounted_movements(), _uncounted_records()
    done: Counter[str] = Counter(movements=0, records=0, refused=0)
    kinds: list[tuple[str, list[tuple[uuid.UUID, uuid.UUID]], Callable[[uuid.UUID, datetime], bool]]] = [
        ("movements", movements, _count_movement),
        ("records", records, _count_record),
    ]
    for name, waiting, count in kinds:
        for row_id, person_id in waiting:
            try:
                with transaction.atomic(), rls_transaction(_as(person_id)):
                    if connection.vendor == "postgresql":
                        with connection.cursor() as cursor:
                            cursor.execute("SET CONSTRAINTS ALL DEFERRED")
                    done[name] += count(row_id, now)
            except DomainError:
                done["refused"] += 1
    return dict(done)

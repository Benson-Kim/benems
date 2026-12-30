"""Finance records as exports. Each reads in the asker's own reach, and every row is checked again on release."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

from django.db.models import Q
from django.utils import timezone

from apps.beneficiaries.services.sealed_text import reveal
from apps.exports.domain.datasets import Column, Reach, Row, RowScope, Sensitivity
from apps.finance.adapters import Gateways
from apps.finance.domain.rules import local_day
from apps.finance.models import EventBudgetLine, FinancialRecord, FundMovement, MissionAllocation
from apps.finance.models.allocations import SEALED_TEXT
from apps.finance.services.child_names import ChildNames
from apps.identity.domain.policy import Action
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.schools.models import School

BATCH = 500
_PLAIN = Sensitivity.NONE
_PERSONAL = Sensitivity.PERSONAL
_AMOUNT = (
    Column("currency", "Currency", _PLAIN),
    Column("amount", "Amount in minor units", _PLAIN),
)


def _within(reach: Reach) -> Q:
    if reach.everything:
        return Q()
    return Q(event_id__in=[scope.scope_id for scope in reach.scopes if scope.scope_type == ScopeType.EVENT])


def _batches[T](rows: Iterator[T]) -> Iterator[list[T]]:
    batch: list[T] = []
    for row in rows:
        batch.append(row)
        if len(batch) == BATCH:
            yield batch
            batch = []
    if batch:
        yield batch


def _event_names(rows: list[EventBudgetLine] | list[FinancialRecord] | list[MissionAllocation]) -> dict[uuid.UUID, str]:
    return {key: event.name for key, event in Gateways.events.get_many(row.event_id for row in rows).items()}


def _child_names(reach: Reach) -> ChildNames | None:
    with rls_transaction(SYSTEM_CONTEXT):
        reader = AppUser.objects.filter(pk=reach.reader_id).first() if reach.reader_id else None
    return ChildNames(reader, timezone.now()) if reader else None


def _state(row: EventBudgetLine | FinancialRecord | MissionAllocation) -> str:
    return "Active" if row.archived_at is None else "Archived"


class BudgetLines:
    key = "finance_budget_lines"
    label = "Event budget lines"
    row_scope = "Budget lines of the events you can see, archived ones included"
    columns = (
        Column("event", "Event", _PLAIN),
        Column("category", "Category", _PLAIN),
        Column("description", "Description", _PERSONAL),
        *_AMOUNT,
        Column("state", "State", _PLAIN),
    )
    withheld = ("Who added each line",)
    read_action = Action.FINANCE_VIEW
    row_sensitivity = Sensitivity.PERSONAL

    def rows(self, reach: Reach) -> Iterator[Row]:
        lines = EventBudgetLine.objects.filter(_within(reach)).order_by("event_id", "created_at", "id")
        for batch in _batches(lines.iterator(chunk_size=BATCH)):
            events = _event_names(batch)
            for line in batch:
                yield Row(
                    RowScope(ScopeType.EVENT, line.event_id),
                    (
                        events.get(line.event_id, ""),
                        line.category,
                        line.description,
                        line.currency,
                        line.planned_minor,
                        _state(line),
                    ),
                )


class FinancialRecords:
    key = "finance_records"
    label = "Event expenses and income"
    row_scope = "Expenses and income of the events you can see, archived ones included"
    columns = (
        Column("event", "Event", _PLAIN),
        Column("date", "Date", _PLAIN),
        Column("kind", "Kind", _PLAIN),
        Column("description", "Description", _PERSONAL),
        Column("counterparty", "Paid to or received from", _PERSONAL),
        Column("reference", "Reference", _PERSONAL),
        *_AMOUNT,
        Column("receipt", "Receipt attached", _PLAIN),
        Column("state", "State", _PLAIN),
    )
    withheld = ("Receipt files", "Who added each record")
    read_action = Action.FINANCE_VIEW
    row_sensitivity = Sensitivity.PERSONAL

    def rows(self, reach: Reach) -> Iterator[Row]:
        records = FinancialRecord.objects.filter(_within(reach)).order_by("event_id", "occurred_on", "id")
        for batch in _batches(records.iterator(chunk_size=BATCH)):
            events = _event_names(batch)
            for record in batch:
                yield Row(
                    RowScope(ScopeType.EVENT, record.event_id),
                    (
                        events.get(record.event_id, ""),
                        record.occurred_on,
                        record.kind,
                        record.description,
                        record.counterparty,
                        record.reference,
                        record.currency,
                        record.amount_minor,
                        "Yes" if record.receipt_document_id else "No",
                        _state(record),
                    ),
                    # The counterparty is a typed name, so each record counts as another person.
                    frozenset({f"financial_record:{record.pk}"}),
                )


class Allocations:
    key = "finance_allocations"
    label = "Mission allocations"
    row_scope = "Allocations of the events you can see, archived ones included"
    columns = (
        Column("event", "Event", _PLAIN),
        Column("recipient_kind", "Recipient kind", _PLAIN),
        Column("recipient", "Recipient", _PERSONAL),
        Column("people", "People supported", _PLAIN),
        Column("support", "Support", _PLAIN),
        Column("description", "Description", _PERSONAL),
        *_AMOUNT,
        Column("status", "Status", _PLAIN),
        Column("paid_on", "Paid", _PLAIN),
        Column("payment_reference", "Payment reference", _PERSONAL),
        Column("state", "State", _PLAIN),
    )
    withheld = (
        "Which fund pool paid",
        "Why an approval was withdrawn",
        "Who drafted, approved and paid",
        "The name of a schoolchild whose record you cannot open: the code stands in its place",
    )
    read_action = Action.FINANCE_VIEW
    row_sensitivity = Sensitivity.PERSONAL

    def rows(self, reach: Reach) -> Iterator[Row]:
        names = _child_names(reach)
        allocations = MissionAllocation.objects.filter(_within(reach)).order_by("event_id", "created_at", "id")
        for batch in _batches(allocations.iterator(chunk_size=BATCH)):
            events = _event_names(batch)
            reveal([row for row in batch if row.names_a_student], *SEALED_TEXT)
            students = Gateways.students.get_many(row.beneficiary_id for row in batch if row.beneficiary_id)
            with rls_transaction(SYSTEM_CONTEXT):
                schools = School.objects.in_bulk({row.school_id for row in batch if row.school_id})
            for row in batch:
                student = students.get(row.beneficiary_id) if row.beneficiary_id else None
                if student is not None:
                    is_named = not student.is_child or (names is not None and names.may_read(student, row.event_id))
                    recipient = student.name if is_named else student.code
                elif row.school_id:
                    recipient = schools[row.school_id].name
                else:
                    recipient = row.need_label
                yield Row(
                    RowScope(ScopeType.EVENT, row.event_id),
                    (
                        events.get(row.event_id, ""),
                        row.recipient_kind,
                        recipient,
                        row.recipient_count or 1,
                        row.support_kind,
                        row.description,
                        row.currency,
                        row.amount_minor,
                        row.status,
                        local_day(row.disbursed_at) if row.disbursed_at else None,
                        row.disbursement_reference,
                        _state(row),
                    ),
                    # A merged duplicate is the same person as the record that was kept.
                    frozenset({f"beneficiary:{student.merged_into_id or student.beneficiary_id}"})
                    if student
                    else frozenset(),
                )


class PoolMovements:
    key = "finance_pool_movements"
    label = "Fund pool movements"
    row_scope = "Every movement in or out of a fund pool"
    columns = (
        Column("pool", "Fund pool", _PLAIN),
        Column("recorded", "Recorded", _PLAIN),
        Column("kind", "Kind", _PLAIN),
        *_AMOUNT,
        Column("reference", "Reference", _PERSONAL),
    )
    withheld = ("Whom an allocation was paid to", "Who recorded each movement")
    read_action = Action.FINANCE_POOL_VIEW
    row_sensitivity = Sensitivity.PERSONAL

    def rows(self, reach: Reach) -> Iterator[Row]:
        if not reach.everything:
            return
        movements = FundMovement.objects.filter(fund_pool__isnull=False).select_related("fund_pool")
        for movement in movements.order_by("recorded_at", "id").iterator(chunk_size=BATCH):
            pool = movement.fund_pool
            yield Row(
                RowScope(ScopeType.ORGANIZATION),
                (
                    pool.code if pool else "",
                    local_day(movement.recorded_at),
                    movement.kind,
                    movement.currency,
                    movement.delta_minor,
                    movement.reference,
                ),
            )


DATASETS = (BudgetLines(), FinancialRecords(), Allocations(), PoolMovements())

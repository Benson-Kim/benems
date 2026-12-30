"""Finance records as people read them: with names in place of ids, and with sealed text opened."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from django.db.models import Model, QuerySet, Sum

from apps.beneficiaries.services.sealed_text import reveal
from apps.finance.adapters import Gateways
from apps.finance.domain.enums import MovementKind
from apps.finance.models import (
    EventBudgetLine,
    FinancialRecord,
    FundMovement,
    FundPool,
    FundPoolRefund,
    FundPoolWithdrawal,
    FXLotConsumption,
    FXLotRestoration,
    MissionAllocation,
)
from apps.finance.models.allocations import SEALED_TEXT
from apps.finance.ports import StudentSnapshot
from apps.finance.services import lots
from apps.finance.services.context import (
    ALLOCATION,
    LINE,
    MOVEMENT,
    POOL,
    RECORD,
    REFUND,
    WITHDRAWAL,
    Caller,
    colleagues,
    find,
    ids_of,
    reading,
)
from apps.finance.services.refunds import REFUNDABLE
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import NotFoundError
from apps.platform.domain.money import Currency
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.schools.models import School

POOLS = Keyset("finance.pools", ("code", "id"))
REFUNDS = Keyset("finance.refunds", ("-created_at", "-id"))
WITHDRAWALS = Keyset("finance.withdrawals", ("-created_at", "-id"))
LINES = Keyset("finance.budget-lines", ("created_at", "id"))
RECORDS = Keyset("finance.records", ("-occurred_on", "-id"))
ALLOCATIONS = Keyset("finance.allocations", ("-created_at", "-id"))
MOVEMENTS = Keyset("finance.movements", ("-recorded_at", "-id"))


@dataclass(frozen=True, slots=True)
class Named[M: Model]:
    """A row and the names of the people it mentions, by account id."""

    row: M
    people: Mapping[uuid.UUID, str]


@dataclass(frozen=True, slots=True)
class AllocationView:
    row: MissionAllocation
    people: Mapping[uuid.UUID, str]
    student: StudentSnapshot | None
    school_name: str
    refunded_minor: int


@dataclass(frozen=True, slots=True)
class PoolMovementView:
    row: FundMovement
    people: Mapping[uuid.UUID, str]
    # The currency the money came from, what it cost there and what it cost in shillings.
    cost: Sequence[tuple[Currency, int, int]]
    refundable_minor: int


@dataclass(frozen=True, slots=True)
class PageOf[V]:
    items: list[V]
    next_cursor: str | None


def _with_people[M: Model](caller: Caller, rows: Sequence[M], *links: str) -> list[Named[M]]:
    people = colleagues(caller, [getattr(row, f"{link}_id") for row in rows for link in links])
    return [Named(row, people) for row in rows]


def _allocation_views(caller: Caller, rows: Sequence[MissionAllocation]) -> list[AllocationView]:
    reveal([row for row in rows if row.names_a_student], *SEALED_TEXT)
    links = ("created_by", "approved_by", "withdrawn_by", "disbursed_by")
    people = colleagues(
        caller,
        [
            *(getattr(row, f"{link}_id") for row in rows for link in links),
            *(person for row in rows for person in row.drafted_by_ids),
        ],
    )
    students = Gateways.students.get_many(row.beneficiary_id for row in rows if row.beneficiary_id is not None)
    with caller.elevated():
        schools = dict(
            School.objects.filter(pk__in={row.school_id for row in rows if row.school_id}).values_list("pk", "name")
        )
    refunded = refunded_by_allocation(rows)
    return [
        AllocationView(
            row,
            people,
            students.get(row.beneficiary_id) if row.beneficiary_id else None,
            schools.get(row.school_id, "") if row.school_id else "",
            refunded.get(row.pk, 0),
        )
        for row in rows
    ]


def refunded_by_allocation(rows: Sequence[MissionAllocation]) -> dict[uuid.UUID, int]:
    """How much of each allocation came back since it was paid, from the legs of its event."""
    back = FundMovement.objects.filter(allocation__in=rows, kind=MovementKind.ALLOCATION_REFUND.value)
    sums = back.values_list("allocation_id").annotate(Sum("delta_minor")).order_by()
    return {allocation_id: -int(amount) for allocation_id, amount in sums if allocation_id is not None}


def _rows[M: Model](
    queryset: QuerySet[M], keyset: Keyset, cursor: str | None, limit: int, *, archived: bool | None = None
) -> CursorPage[M]:
    if archived is not None:
        queryset = queryset.filter(archived_at__isnull=not archived)
    return cursor_page(queryset, keyset, cursor=cursor, limit=limit)


def _open_event(caller: Caller, event_id: uuid.UUID) -> None:
    caller.authorize(Action.FINANCE_VIEW, event_id=event_id)
    if event_id not in Gateways.events.get_many([event_id]):
        raise NotFoundError("Event not found.")


# --- Pools ----------------------------------------------------------------------------------------


def list_pools(user: AppUser, *, archived: bool, cursor: str | None, limit: int, now: datetime) -> CursorPage[FundPool]:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_POOL_VIEW)
        page = _rows(FundPool.objects.all(), POOLS, cursor, limit, archived=archived)
        caller.disclose(POOL, ids_of(page.items))
        return page


def get_pool(user: AppUser, pool_id: uuid.UUID, *, now: datetime) -> FundPool:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_POOL_VIEW)
        pool = find(FundPool.objects.all(), pool_id, "Fund pool")
        caller.disclose(POOL, [pool.pk])
        return pool


def list_withdrawals(
    user: AppUser, pool_id: uuid.UUID, *, cursor: str | None, limit: int, now: datetime
) -> PageOf[Named[FundPoolWithdrawal]]:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_POOL_VIEW)
        find(FundPool.objects.all(), pool_id, "Fund pool")
        page = _rows(FundPoolWithdrawal.objects.filter(fund_pool_id=pool_id), WITHDRAWALS, cursor, limit)
        caller.disclose(WITHDRAWAL, ids_of(page.items))
        return PageOf(_named_withdrawals(caller, page.items), page.next_cursor)


def _named_withdrawals(caller: Caller, rows: Sequence[FundPoolWithdrawal]) -> list[Named[FundPoolWithdrawal]]:
    return _with_people(caller, rows, "requested_by", "approved_by", "executed_by")


def get_withdrawal(user: AppUser, withdrawal_id: uuid.UUID, *, now: datetime) -> Named[FundPoolWithdrawal]:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_POOL_VIEW)
        row = find(FundPoolWithdrawal.objects.all(), withdrawal_id, "Withdrawal")
        caller.disclose(WITHDRAWAL, [row.pk])
        return _named_withdrawals(caller, [row])[0]


def describe_withdrawal(user: AppUser, row: FundPoolWithdrawal, *, now: datetime) -> Named[FundPoolWithdrawal]:
    """What a write has just changed and disclosed, for its answer."""
    with reading(user, now) as caller:
        return _named_withdrawals(caller, [row])[0]


def _refunds() -> QuerySet[FundPoolRefund]:
    return FundPoolRefund.objects.select_related("payment")


def _named_refunds(caller: Caller, rows: Sequence[FundPoolRefund]) -> list[Named[FundPoolRefund]]:
    return _with_people(caller, rows, "recorded_by", "confirmed_by", "rejected_by")


def list_refunds(
    user: AppUser, pool_id: uuid.UUID, *, cursor: str | None, limit: int, now: datetime
) -> PageOf[Named[FundPoolRefund]]:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_POOL_VIEW)
        find(FundPool.objects.all(), pool_id, "Fund pool")
        page = _rows(_refunds().filter(fund_pool_id=pool_id), REFUNDS, cursor, limit)
        caller.disclose(REFUND, ids_of(page.items))
        return PageOf(_named_refunds(caller, page.items), page.next_cursor)


def get_refund(user: AppUser, refund_id: uuid.UUID, *, now: datetime) -> Named[FundPoolRefund]:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_POOL_VIEW)
        row = find(_refunds(), refund_id, "Refund")
        caller.disclose(REFUND, [row.pk])
        return _named_refunds(caller, [row])[0]


def describe_refund(user: AppUser, row: FundPoolRefund, *, now: datetime) -> Named[FundPoolRefund]:
    """What a write has just changed and disclosed, for its answer."""
    with reading(user, now) as caller:
        return _named_refunds(caller, [find(_refunds(), row.pk, "Refund")])[0]


def list_pool_movements(
    user: AppUser, pool_id: uuid.UUID, *, cursor: str | None, limit: int, now: datetime
) -> PageOf[PoolMovementView]:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_POOL_VIEW)
        find(FundPool.objects.all(), pool_id, "Fund pool")
        page = _movements(caller, FundMovement.objects.filter(fund_pool_id=pool_id), cursor, limit)
        rows = [view.row for view in page.items]
        costs = _costs(rows)
        left = lots.refundable(row.pk for row in rows if row.kind in REFUNDABLE)
        return PageOf(
            [
                PoolMovementView(view.row, view.people, costs[view.row.pk], left.get(view.row.pk, 0))
                for view in page.items
            ],
            page.next_cursor,
        )


def _costs(rows: Sequence[FundMovement]) -> Mapping[uuid.UUID, Sequence[tuple[Currency, int, int]]]:
    """What payments took out of the lots of their pool, and what refunds put back."""
    costs: defaultdict[uuid.UUID, list[tuple[Currency, int, int]]] = defaultdict(list)
    for parts, origin_of in (
        (FXLotConsumption.objects.filter(movement__in=rows), "lot__origin_currency"),
        (FXLotRestoration.objects.filter(movement__in=rows), "consumption__lot__origin_currency"),
    ):
        sums = (
            parts.values_list("movement_id", origin_of)
            .annotate(Sum("origin_basis_minor"), Sum("functional_kes_minor"))
            .order_by("movement_id", origin_of)
        )
        for movement_id, currency, origin, functional in sums:
            costs[movement_id].append((Currency(currency), int(origin), int(functional)))
    return costs


# --- Events ---------------------------------------------------------------------------------------


def list_event_movements(
    user: AppUser, event_id: uuid.UUID, *, cursor: str | None, limit: int, now: datetime
) -> PageOf[Named[FundMovement]]:
    with reading(user, now) as caller:
        _open_event(caller, event_id)
        return _movements(caller, FundMovement.objects.filter(event_id=event_id), cursor, limit)


def _movements(
    caller: Caller, queryset: QuerySet[FundMovement], cursor: str | None, limit: int
) -> PageOf[Named[FundMovement]]:
    page = _rows(queryset, MOVEMENTS, cursor, limit)
    caller.disclose(MOVEMENT, ids_of(page.items))
    return PageOf(_with_people(caller, page.items, "recorded_by"), page.next_cursor)


def list_lines(
    user: AppUser, event_id: uuid.UUID, *, archived: bool, cursor: str | None, limit: int, now: datetime
) -> CursorPage[EventBudgetLine]:
    with reading(user, now) as caller:
        _open_event(caller, event_id)
        page = _rows(EventBudgetLine.objects.filter(event_id=event_id), LINES, cursor, limit, archived=archived)
        caller.disclose(LINE, ids_of(page.items))
        return page


def get_line(user: AppUser, line_id: uuid.UUID, *, now: datetime) -> EventBudgetLine:
    with reading(user, now) as caller:
        row = find(EventBudgetLine.objects.all(), line_id, "Budget line")
        caller.authorize(Action.FINANCE_VIEW, event_id=row.event_id)
        caller.disclose(LINE, [row.pk])
        return row


def list_records(
    user: AppUser, event_id: uuid.UUID, *, archived: bool, cursor: str | None, limit: int, now: datetime
) -> CursorPage[FinancialRecord]:
    with reading(user, now) as caller:
        _open_event(caller, event_id)
        page = _rows(FinancialRecord.objects.filter(event_id=event_id), RECORDS, cursor, limit, archived=archived)
        caller.disclose(RECORD, ids_of(page.items))
        return page


def get_record(user: AppUser, record_id: uuid.UUID, *, now: datetime) -> FinancialRecord:
    with reading(user, now) as caller:
        row = find(FinancialRecord.objects.all(), record_id, "Financial record")
        caller.authorize(Action.FINANCE_VIEW, event_id=row.event_id)
        caller.disclose(RECORD, [row.pk])
        return row


def list_allocations(
    user: AppUser, event_id: uuid.UUID, *, archived: bool, cursor: str | None, limit: int, now: datetime
) -> PageOf[AllocationView]:
    with reading(user, now) as caller:
        _open_event(caller, event_id)
        page = _rows(MissionAllocation.objects.filter(event_id=event_id), ALLOCATIONS, cursor, limit, archived=archived)
        caller.disclose(ALLOCATION, ids_of(page.items))
        return PageOf(_allocation_views(caller, page.items), page.next_cursor)


def get_allocation(user: AppUser, allocation_id: uuid.UUID, *, now: datetime) -> AllocationView:
    with reading(user, now) as caller:
        row = find(MissionAllocation.objects.all(), allocation_id, "Allocation")
        caller.authorize(Action.FINANCE_VIEW, event_id=row.event_id)
        caller.disclose(ALLOCATION, [row.pk])
        return _allocation_views(caller, [row])[0]


def describe_allocation(user: AppUser, row: MissionAllocation, *, now: datetime) -> AllocationView:
    """What a write has just changed and disclosed, for its answer. Do not save ``row`` again: its text is open."""
    with reading(user, now) as caller:
        return _allocation_views(caller, [row])[0]

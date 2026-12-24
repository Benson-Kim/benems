"""Fund pools and their ledger, for reading. Only organization-wide access reaches them."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from django.db.models import Q, QuerySet, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.finance.domain.allocations import EFFECTS, MovementKind
from apps.finance.models import FundMovement, FundPool
from apps.identity.domain.policy import Action, AuthorizationContext
from apps.identity.models import AppUser
from apps.identity.services.authorization import authorize
from apps.platform.domain.errors import NotFoundError
from apps.platform.services.paging import CursorPage, Keyset, cursor_page

POOLS = Keyset("fund-pools", ("-created_at", "id"))
MOVEMENTS = Keyset("fund-movements", ("-created_at", "id"))


@dataclass(frozen=True, slots=True)
class LedgerTotals:
    balance_minor: int
    reserved_minor: int
    spent_minor: int

    def matches(self, pool: FundPool) -> bool:
        return (self.balance_minor, self.reserved_minor, self.spent_minor) == (
            pool.pool_balance_minor,
            pool.reserved_minor,
            pool.spent_minor,
        )


def list_pools(user: AppUser, *, cursor: str | None, limit: int, now: datetime | None = None) -> CursorPage[FundPool]:
    authorize(user, Action.BUDGET_VIEW, AuthorizationContext(now=now or timezone.now()))
    return cursor_page(FundPool.objects.all(), POOLS, cursor=cursor, limit=limit)


def get_pool(user: AppUser, pool_id: uuid.UUID, now: datetime | None = None) -> FundPool:
    authorize(user, Action.BUDGET_VIEW, AuthorizationContext(now=now or timezone.now()))
    pool = FundPool.objects.filter(pk=pool_id).first()
    if pool is None:
        raise NotFoundError()
    return pool


def _with_sums() -> QuerySet[FundPool]:
    """Pools with their movements summed by kind in the same statement, so both are read at one moment."""
    return FundPool.objects.annotate(
        **{
            _sum_of(kind): Coalesce(Sum("movements__amount_minor", filter=Q(movements__kind=kind.value)), Value(0))
            for kind in MovementKind
        }
    )


def _sum_of(kind: MovementKind) -> str:
    return f"sum_{kind.value.lower()}"


def _totals(pool: FundPool) -> LedgerTotals:
    sums = {kind: int(getattr(pool, _sum_of(kind))) for kind in MovementKind}
    return LedgerTotals(
        balance_minor=sum(EFFECTS[kind].balance * total for kind, total in sums.items()),
        reserved_minor=sum(EFFECTS[kind].reserved * total for kind, total in sums.items()),
        spent_minor=sum(EFFECTS[kind].spent * total for kind, total in sums.items()),
    )


def ledger_totals(pool_id: uuid.UUID) -> LedgerTotals:
    """What the pool's balances should be, added up from its movements."""
    return _totals(_with_sums().get(pk=pool_id))


def get_pool_with_ledger(user: AppUser, pool_id: uuid.UUID, now: datetime | None = None) -> tuple[FundPool, bool]:
    """One pool, and whether its balances agree with its movements."""
    authorize(user, Action.BUDGET_VIEW, AuthorizationContext(now=now or timezone.now()))
    pool = _with_sums().filter(pk=pool_id).first()
    if pool is None:
        raise NotFoundError()
    return pool, _totals(pool).matches(pool)


def list_movements(
    user: AppUser, pool_id: uuid.UUID, *, cursor: str | None, limit: int, now: datetime | None = None
) -> CursorPage[FundMovement]:
    pool = get_pool(user, pool_id, now)
    return cursor_page(FundMovement.objects.filter(fund_pool=pool), MOVEMENTS, cursor=cursor, limit=limit)

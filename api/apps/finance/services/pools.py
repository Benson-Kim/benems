"""Changes to fund pools. Every one that moves money adds a ledger row."""

from __future__ import annotations

import uuid
from datetime import datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.finance.domain.allocations import MovementKind
from apps.finance.domain.money import MAX_MINOR, Currency
from apps.finance.models import FundMovement, FundPool, assert_moves_money
from apps.finance.services.locks import lock_finance
from apps.identity.domain.policy import Action, AuthorizationContext
from apps.identity.models import AppUser
from apps.identity.services.authorization import authorize
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.http.etag import IfMatch
from apps.platform.services.acting import hold_accounts, record_success

NAME_TAKEN = "A fund pool with that name already exists."
ADJUSTMENTS = frozenset({MovementKind.DEPOSIT, MovementKind.WITHDRAWAL})
BALANCES = ("pool_balance_minor", "reserved_minor", "spent_minor")


def create_pool(user: AppUser, *, name: str, currency: Currency, now: datetime | None = None) -> FundPool:
    now = now or timezone.now()
    decision = authorize(user, Action.FUND_POOL_MANAGE, AuthorizationContext(now=now))
    hold_accounts(user)
    try:
        with transaction.atomic():
            pool = FundPool.objects.create(name=name, currency=currency.value, created_at=now, updated_at=now)
    except IntegrityError:
        raise ConflictError(NAME_TAKEN) from None
    record_success(user, decision, "finance.pool.create", "fund_pool", pool.pk, {"currency": currency.value})
    return pool


def rename_pool(
    user: AppUser, pool_id: uuid.UUID, name: str, if_match: IfMatch, now: datetime | None = None
) -> FundPool:
    now = now or timezone.now()
    decision = authorize(user, Action.FUND_POOL_MANAGE, AuthorizationContext(now=now))
    pool = lock_finance(user, pools=[pool_id]).pools[pool_id]
    if_match.check(pool.version)
    pool.name = name
    try:
        with transaction.atomic():
            pool.save_revision(["name"], now)
    except IntegrityError:
        raise ConflictError(NAME_TAKEN) from None
    record_success(user, decision, "finance.pool.update", "fund_pool", pool.pk)
    return pool


def adjust_pool(
    user: AppUser,
    pool_id: uuid.UUID,
    *,
    kind: MovementKind,
    amount_minor: int,
    reason: str,
    if_match: IfMatch,
    now: datetime | None = None,
) -> FundPool:
    """Put money into the pool, or take out money that is neither reserved nor spent."""
    now = now or timezone.now()
    decision = authorize(user, Action.FUND_POOL_MANAGE, AuthorizationContext(now=now))
    if kind not in ADJUSTMENTS:
        raise ValidationError("A pool is adjusted by a deposit or a withdrawal.")
    assert_moves_money(amount_minor)
    pool = lock_finance(user, pools=[pool_id]).pools[pool_id]
    if_match.check(pool.version)
    pool.post_movement(kind, amount_minor)
    if pool.pool_balance_minor > MAX_MINOR:
        raise ValidationError("That amount takes the pool over the largest balance it can hold.")
    pool.save_revision(BALANCES, now)
    movement = FundMovement.objects.create(
        fund_pool=pool, kind=kind.value, amount_minor=amount_minor, reason=reason, actor=user, created_at=now
    )
    record_success(
        user,
        decision,
        "finance.pool.adjust",
        "fund_pool",
        pool.pk,
        {"movement_id": str(movement.pk), "kind": kind.value, "amount_minor": amount_minor},
    )
    return pool

"""Fund pools: opening and closing them, and recording money that comes in."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from django.db.models import Q

from apps.finance.domain import rules
from apps.finance.domain.budget_governance import PoolRestrictionSpec
from apps.finance.domain.enums import FxTransferStatus, WithdrawalStatus
from apps.finance.domain.fx import CASH_ACCOUNTS
from apps.finance.models import ChartOfAccount, FundPool, FundPoolWithdrawal, FXConversionTransfer
from apps.finance.services import journal, ledger
from apps.finance.services.context import POOL, Caller, hold_pool, save_or_explain, writing
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.domain.money import Currency
from apps.platform.records import VersionGuard
from apps.workspaces.models import CommitteeWorkspace

REFUSALS = {"finance_pool_unique_code": ConflictError("Another fund pool already has this code.")}
OPEN_WITHDRAWALS = (WithdrawalStatus.PENDING.value, WithdrawalStatus.APPROVED.value)
OPEN_TRANSFERS = (FxTransferStatus.INITIATED.value, FxTransferStatus.APPROVED.value)


UNRESTRICTED = PoolRestrictionSpec()


def _require_committees(caller: Caller, restriction: PoolRestrictionSpec) -> None:
    wanted = restriction.allowed_committee_ids
    if not wanted:
        return
    with caller.elevated():
        known = CommitteeWorkspace.objects.filter(
            pk__in=wanted, archived_at__isnull=True, is_safeguarding_compartment=False
        ).count()
    if known != len(wanted):
        raise ValidationError("Choose committees that exist and are still at work.")


def _asset_account(caller: Caller, currency: Currency) -> ChartOfAccount:
    code = CASH_ACCOUNTS[currency]
    with caller.elevated():
        account = ChartOfAccount.objects.filter(code=code, is_posting_allowed=True).first()
    if account is None:
        raise ConflictError(f"Account {code} takes no entries. Ask finance staff to open it.")
    return account


def _code(code: str) -> str:
    return code.strip().upper()


def create_pool(
    user: AppUser,
    *,
    code: str,
    name: str,
    currency: Currency,
    now: datetime,
    restriction: PoolRestrictionSpec = UNRESTRICTED,
) -> FundPool:
    """The conditions are set here for good: money that came in under them never loses them."""
    restriction.check()
    with writing(user, now) as caller:
        decision = caller.authorize(Action.FINANCE_POOL_MANAGE)
        _require_committees(caller, restriction)
        pool = FundPool(
            code=_code(code),
            name=name.strip(),
            currency=currency.value,
            asset_account=_asset_account(caller, currency),
            restriction_kind=restriction.kind.value,
            allowed_committee_ids=sorted(restriction.allowed_committee_ids),
            allowed_categories=sorted(restriction.allowed_categories),
            max_admin_overhead_bps=restriction.max_admin_overhead_bps,
            available_from=restriction.available_from,
            restriction_expires_on=restriction.expires_on,
            created_by=user,
            created_at=now,
            updated_at=now,
        )
        save_or_explain(lambda: pool.save(force_insert=True), REFUSALS)
        caller.finish(
            decision,
            "finance.pool.create",
            POOL,
            pool.pk,
            {"currency": pool.currency, "restriction": pool.restriction_kind},
        )
        return pool


def update_pool(
    user: AppUser, pool_id: uuid.UUID, changes: Mapping[str, Any], *, expected: VersionGuard, now: datetime
) -> FundPool:
    """``changes`` holds only the fields to change: code and name."""
    with writing(user, now) as caller:
        decision = caller.authorize(Action.FINANCE_POOL_MANAGE)
        pool = hold_pool(pool_id)
        expected.check(pool.version)
        pool.require_active()
        values = dict(changes)
        if "code" in values:
            values["code"] = _code(values["code"])
        changed = pool.apply(values)
        if changed:
            save_or_explain(lambda: pool.save_revision(changed, now), REFUSALS)
        caller.finish(decision, "finance.pool.update", POOL, pool.pk, {"fields": sorted(changed)})
        return pool


def archive_pool(user: AppUser, pool_id: uuid.UUID, reason: str, *, expected: VersionGuard, now: datetime) -> FundPool:
    with writing(user, now) as caller:
        decision = caller.authorize(Action.FINANCE_POOL_MANAGE)
        pool = hold_pool(pool_id)
        expected.check(pool.version)
        if pool.balance_minor:
            raise ConflictError("This pool still holds money. Move it out before archiving the pool.")
        if FundPoolWithdrawal.objects.filter(fund_pool=pool, status__in=OPEN_WITHDRAWALS).exists():
            raise ConflictError("This pool has a withdrawal that is not settled. Settle it before archiving the pool.")
        with caller.elevated():
            sides = Q(source_pool=pool) | Q(dest_pool=pool)
            if FXConversionTransfer.objects.filter(sides, status__in=OPEN_TRANSFERS).exists():
                raise ConflictError("Money is on its way between this pool and another. Settle or cancel that first.")
        pool.archive(user, reason, now)
        caller.finish(decision, "finance.pool.archive", POOL, pool.pk, {})
        return pool


def restore_pool(user: AppUser, pool_id: uuid.UUID, *, expected: VersionGuard, now: datetime) -> FundPool:
    with writing(user, now) as caller:
        decision = caller.authorize(Action.FINANCE_POOL_MANAGE)
        pool = hold_pool(pool_id)
        expected.check(pool.version)
        pool.restore(now)
        caller.finish(decision, "finance.pool.restore", POOL, pool.pk, {})
        return pool


def deposit(user: AppUser, pool_id: uuid.UUID, *, amount_minor: int, reference: str, now: datetime) -> FundPool:
    """Adding money does not depend on the balance the person saw, so it takes no version."""
    rules.check_amount(amount_minor)
    with writing(user, now) as caller:
        decision = caller.authorize(Action.FINANCE_POOL_MANAGE)
        pool = hold_pool(pool_id)
        pool.move(amount_minor, now)
        movement = ledger.record_deposit(pool, amount_minor, reference=reference.strip(), by=user, now=now)
        journal.count_movement(caller, movement)
        caller.finish(
            decision,
            "finance.pool.deposit",
            POOL,
            pool.pk,
            {"movement_id": str(movement.pk), "amount_minor": amount_minor, "currency": pool.currency},
        )
        return pool

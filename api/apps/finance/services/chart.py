"""The chart of accounts: adding an account, renaming it and closing it to new entries."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.db.models import Exists, OuterRef, QuerySet

from apps.finance.domain.ledger import (
    INCREASED_BY,
    AccountCategory,
    FunctionalExpenseClass,
    NetAssetClass,
    NormalBalance,
)
from apps.finance.domain.posting import ALWAYS_NEEDED
from apps.finance.models import ChartOfAccount
from apps.finance.services.context import LEDGER_ACCOUNT, find, lock_for_ledger, save_or_explain, writing
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.domain.money import Currency
from apps.platform.records import VersionGuard

WHAT = "Account"
REFUSALS = {"finance_account_unique_code": ConflictError("Another account already has this code.")}


@dataclass(frozen=True, slots=True)
class AccountDetails:
    code: str
    name: str
    account_type: AccountCategory
    normal_balance: NormalBalance | None = None
    parent_id: uuid.UUID | None = None
    net_asset_class: NetAssetClass = NetAssetClass.NOT_APPLICABLE
    functional_expense_class: FunctionalExpenseClass = FunctionalExpenseClass.NOT_APPLICABLE
    currency_lock: Currency | None = None
    is_posting_allowed: bool = True

    def check(self) -> None:
        is_expense = self.account_type == AccountCategory.EXPENSE
        if is_expense != (self.functional_expense_class != FunctionalExpenseClass.NOT_APPLICABLE):
            raise ValidationError("Say what an expense account is spent on. Other accounts have no such purpose.")
        is_restricted = self.account_type in {AccountCategory.NET_ASSETS, AccountCategory.REVENUE}
        if is_restricted != (self.net_asset_class != NetAssetClass.NOT_APPLICABLE):
            raise ValidationError(
                "Say whether donors restrict what is on a net assets or revenue account. Other accounts take neither."
            )


def _require_parent(parent_id: uuid.UUID, account_type: AccountCategory) -> None:
    parent = find(ChartOfAccount.objects.all(), parent_id, "Parent account")
    if parent.account_type != account_type:
        raise ValidationError("An account is of the same kind as the account it belongs under.")
    if parent.is_posting_allowed:
        raise ConflictError("The parent account takes entries itself. Close it to entries before adding under it.")


def with_children() -> QuerySet[ChartOfAccount]:
    """Accounts that know whether others are under them, as ``why_posting_is_fixed`` needs."""
    return ChartOfAccount.objects.annotate(has_children=Exists(ChartOfAccount.objects.filter(parent=OuterRef("pk"))))


def why_posting_is_fixed(account: ChartOfAccount, *, has_children: bool) -> str | None:
    """Why it can be neither opened to entries nor closed to them; None when it can."""
    if account.is_posting_allowed:
        if account.code in ALWAYS_NEEDED:
            return "Money recorded elsewhere is counted on this account, so it stays open to entries."
        return None
    return "This account has accounts under it. Post to one of those instead." if has_children else None


def create_account(user: AppUser, details: AccountDetails, *, now: datetime) -> ChartOfAccount:
    details.check()
    with writing(user, now) as caller:
        decision = caller.authorize(Action.FINANCE_LEDGER_KEEP)
        with caller.elevated():
            if details.parent_id is not None:
                _require_parent(details.parent_id, details.account_type)
            account = ChartOfAccount(
                code=details.code.strip().upper(),
                name=details.name.strip(),
                account_type=details.account_type.value,
                normal_balance=(details.normal_balance or INCREASED_BY[details.account_type]).value,
                parent_id=details.parent_id,
                net_asset_class=details.net_asset_class.value,
                functional_expense_class=details.functional_expense_class.value,
                currency_lock=details.currency_lock.value if details.currency_lock else "",
                is_posting_allowed=details.is_posting_allowed,
                created_at=now,
                updated_at=now,
            )
            save_or_explain(lambda: account.save(force_insert=True), REFUSALS)
        caller.finish(decision, "finance.account.create", LEDGER_ACCOUNT, account.pk, {"code": account.code})
        return account


def update_account(
    user: AppUser, account_id: uuid.UUID, changes: Mapping[str, Any], *, expected: VersionGuard, now: datetime
) -> ChartOfAccount:
    """``changes`` holds only the fields to change: name and is_posting_allowed."""
    with writing(user, now) as caller:
        decision = caller.authorize(Action.FINANCE_LEDGER_KEEP)
        account = lock_for_ledger(caller, ChartOfAccount, account_id, WHAT)
        expected.check(account.version)
        with caller.elevated():
            if changes.get("is_posting_allowed", account.is_posting_allowed) != account.is_posting_allowed:
                refusal = why_posting_is_fixed(account, has_children=account.children.exists())
                if refusal is not None:
                    raise ConflictError(refusal)
            changed = account.apply(changes)
            if changed:
                account.save_revision(changed, now)
        caller.finish(
            decision,
            "finance.account.update",
            LEDGER_ACCOUNT,
            account.pk,
            {"code": account.code, "fields": sorted(changed), "is_posting_allowed": account.is_posting_allowed},
        )
        return account

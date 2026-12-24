"""Other people's accounts, which row-level security hides from the person asking."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

from apps.identity.models import AppUser
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction


def usable_account(account_id: uuid.UUID) -> AppUser | None:
    """The account, or None when there is none or it may not be used at the moment."""
    with rls_transaction(SYSTEM_CONTEXT):
        account = AppUser.objects.filter(pk=account_id).first()
    return account if account is not None and account.access_refusal() is None else None


def attach_accounts(rows: Iterable[Any], field: str) -> None:
    """Fill the account ``field`` of each row. Joining it in the query instead would drop the row whenever the
    account is hidden, so entries written by colleagues would be missing from lists."""
    rows = list(rows)
    with rls_transaction(SYSTEM_CONTEXT):
        accounts = AppUser.objects.in_bulk({getattr(row, f"{field}_id") for row in rows})
    for row in rows:
        setattr(row, field, accounts[getattr(row, f"{field}_id")])

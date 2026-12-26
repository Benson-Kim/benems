"""The locks identity services take. ``apps.platform.services.lock_order`` states the order all of them follow."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterable

from django.db import connection

from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.platform.domain.text import fold_label
from apps.platform.services.lock_order import LockRank, assert_lock_rank

_ADMIN_ROSTER_LOCK = 7_150_301_002
# The first of two keys, a space apart from the single-key locks.
_SCOPE_NAME_LOCKS = 71_503_010


def lock_admin_roster() -> None:
    """Serialize changes that can remove a System Admin, so two admins removing each other cannot
    both pass the last-admin check. Held to the end of the transaction; taken only on those rare paths."""
    assert_lock_rank(LockRank.ROSTER_AND_SCOPE_NAME, "administrator roster")
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_ADMIN_ROSTER_LOCK])


def lock_scope_name(kind: str, name: str) -> None:
    """Serialize registering an event or school with giving access to it by name. Neither sees the other's
    uncommitted row, so unserialized the access would keep a bare name that no longer matches anything."""
    if kind not in {ScopeType.EVENT, ScopeType.SCHOOL}:
        return
    assert_lock_rank(LockRank.ROSTER_AND_SCOPE_NAME, "scope name", step=1)
    if connection.vendor == "postgresql":
        digest = hashlib.sha256(f"{kind}:{fold_label(name)}".encode()).digest()
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(%s, %s)",
                [_SCOPE_NAME_LOCKS, int.from_bytes(digest[:4], signed=True)],
            )


def _names(account_ids: Iterable[uuid.UUID], *strengths: str) -> set[tuple[str, uuid.UUID]]:
    return {(strength, account_id) for strength in strengths for account_id in account_ids}


def lock_accounts(*account_ids: uuid.UUID | None) -> dict[uuid.UUID, AppUser]:
    """Lock these accounts in ascending id order and return them as they stand now. Unknown ids are left out.

    The weaker lock mode still blocks every change to the row, and lets rows that merely reference the
    account be written meanwhile.
    """
    wanted = {account_id for account_id in account_ids if account_id is not None}
    assert_lock_rank(LockRank.ACCOUNTS, "accounts", names=_names(wanted, "shared", "own"))
    return {
        user.pk: user for user in AppUser.objects.select_for_update(no_key=True).filter(pk__in=wanted).order_by("pk")
    }


def hold_accounts(*account_ids: uuid.UUID) -> None:
    """Keep these accounts and the access they carry as they are until the transaction ends, without stopping
    others from holding them too. Changing someone's grants or closing their account changes this row."""
    assert_lock_rank(LockRank.ACCOUNTS, "accounts", names=_names(account_ids, "shared"))
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT 1 FROM identity_appuser WHERE id = ANY(%s) ORDER BY id FOR SHARE", [sorted(set(account_ids))]
            )

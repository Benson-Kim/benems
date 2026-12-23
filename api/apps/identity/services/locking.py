"""The order in which identity services take locks. Every transaction follows it, so no two can wait on each other:

1. the idempotency lock of the request,
2. the administrator roster lock,
3. the name of an event or school, when it is registered, renamed or given access to by name,
4. every account the change involves, actor included, in one ``lock_accounts`` call,
5. the registered scope that a grant or invitation will name,
6. sessions, authenticators, grants, invitations and requests,
7. the audit chain lock, taken by ``record_audit_event`` after every other write, outbox messages included.
"""

from __future__ import annotations

import hashlib
import uuid

from django.db import connection

from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.platform.domain.text import fold_label

_ADMIN_ROSTER_LOCK = 7_150_301_002
# The first of two keys, a space apart from the single-key locks.
_SCOPE_NAME_LOCKS = 71_503_010


def lock_admin_roster() -> None:
    """Serialize changes that can remove a System Admin, so two admins removing each other cannot
    both pass the last-admin check. Held to the end of the transaction; taken only on those rare paths."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_ADMIN_ROSTER_LOCK])


def lock_scope_name(kind: str, name: str) -> None:
    """Serialize registering an event or school with giving access to it by name. Neither sees the other's
    uncommitted row, so unserialized the access would keep a bare name that no longer matches anything."""
    if connection.vendor == "postgresql" and kind in {ScopeType.EVENT, ScopeType.SCHOOL}:
        digest = hashlib.sha256(f"{kind}:{fold_label(name)}".encode()).digest()
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(%s, %s)",
                [_SCOPE_NAME_LOCKS, int.from_bytes(digest[:4], signed=True)],
            )


def lock_accounts(*account_ids: uuid.UUID | None) -> dict[uuid.UUID, AppUser]:
    """Lock these accounts in ascending id order and return them as they stand now. Unknown ids are left out.

    The weaker lock mode still blocks every change to the row, and lets rows that merely reference the
    account be written meanwhile.
    """
    wanted = {account_id for account_id in account_ids if account_id is not None}
    return {
        user.pk: user for user in AppUser.objects.select_for_update(no_key=True).filter(pk__in=wanted).order_by("pk")
    }

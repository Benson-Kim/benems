"""Who a row that belongs to a scope is open to, as SQL clauses for row-level security policies."""

from __future__ import annotations

from collections.abc import Sequence

from apps.platform.db.row_policies import holds_any, holds_org_wide, plain_column, role_array

SCOPED_KINDS = ("EVENT", "SCHOOL", "RETREAT_DAY", "RETREAT_SESSION", "GRADUATE", "COMMITTEE", "DONOR_PARTNER")


def covers_row(roles: Sequence[str], row: str = "") -> str:
    """A live grant in one of ``roles`` reaches the scope the row belongs to. ``row`` is its alias."""
    kind, scope = (plain_column(f"{row}.{name}" if row else name) for name in ("scope_type", "scope_id"))
    names = role_array(roles)
    scoped = " OR ".join(
        f"({kind} = '{one}' AND {scope} = ANY ((SELECT app_granted_scope_ids('{one}', {names}))::uuid[]))"
        for one in SCOPED_KINDS
    )
    return f"({holds_org_wide(roles)} OR {scoped})"


def covers_or_shared(roles: Sequence[str], row: str = "") -> str:
    """As ``covers_row``, and what belongs to the whole organization is open to every holder of ``roles``."""
    kind = plain_column(f"{row}.scope_type" if row else "scope_type")
    return f"(({kind} = 'ORGANIZATION' AND {holds_any(roles)}) OR {covers_row(roles, row)})"

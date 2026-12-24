"""SQL for row-level security on an app's tables, for use in migrations.

The grant checks sit in their own SELECT so the database evaluates them once per statement, not once per row.
Names go into the SQL as text, so anything but a plain name, scope kind or role is refused.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

SYSTEM = "(SELECT app_is_system())"
ACTOR = "(SELECT app_actor_id())"

# {table: {policy name: clause}}
Policies = Mapping[str, Mapping[str, str]]

_NAME = re.compile(r"[a-z_][a-z0-9_]{0,62}")
_COLUMN = re.compile(r"([a-z_][a-z0-9_]{0,62}\.)?[a-z_][a-z0-9_]{0,62}")
_KIND = re.compile(r"[A-Z][A-Z_]{0,31}")
_ROLE = re.compile(r"[A-Za-z][A-Za-z ]{0,63}")
_SIGNATURE = re.compile(r"[a-z_][a-z0-9_]{0,62}\([a-z0-9_\[\], ]*\)")


def _checked(pattern: re.Pattern[str], value: str, what: str) -> str:
    if not pattern.fullmatch(value):
        raise ValueError(f"Not a plain {what}: {value!r}")
    return value


def role_array(roles: tuple[str, ...]) -> str:
    if not roles:
        raise ValueError("Name at least one role.")
    return "ARRAY[" + ", ".join(f"'{_checked(_ROLE, role, 'role name')}'" for role in roles) + "]::text[]"


def holds_role(roles: tuple[str, ...]) -> str:
    """The actor holds a live grant with one of ``roles`` in any scope."""
    return f"(SELECT app_has_role({role_array(roles)}))"


def org_wide(roles: tuple[str, ...]) -> str:
    return f"(SELECT app_has_org_grant({role_array(roles)}))"


def covers(roles: tuple[str, ...], kind: str, column: str) -> str:
    """The actor holds one of ``roles`` organization-wide or on the scope whose id is in ``column``."""
    _checked(_KIND, kind, "scope kind")
    _checked(_COLUMN, column, "column name")
    # Without the cast the inner SELECT would be read as a list of rows, not as one array.
    granted = f"(SELECT app_granted_scope_ids('{kind}', {role_array(roles)}))::uuid[]"
    return f"({org_wide(roles)} OR {column} = ANY ({granted}))"


def select(condition: str) -> str:
    return f"FOR SELECT USING ({SYSTEM} OR {condition})"


def insert(condition: str) -> str:
    return f"FOR INSERT WITH CHECK ({SYSTEM} OR {condition})"


def update(condition: str) -> str:
    return f"FOR UPDATE USING ({SYSTEM} OR {condition}) WITH CHECK ({SYSTEM} OR {condition})"


def delete(condition: str) -> str:
    return f"FOR DELETE USING ({SYSTEM} OR {condition})"


def row_security_sql(tables: Policies) -> tuple[list[str], list[str]]:
    """Forward and reverse statements that enable and force row-level security with the given policies."""
    statements = [_table_security_sql(table, policies) for table, policies in tables.items()]
    return [sql for forward, _ in statements for sql in forward], [sql for _, reverse in statements for sql in reverse]


def _table_security_sql(name: str, policies: Mapping[str, str]) -> tuple[list[str], list[str]]:
    table = _checked(_NAME, name, "table name")
    named = {_checked(_NAME, f"{table}_{suffix}", "policy name"): clause for suffix, clause in policies.items()}
    forward = [
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
        f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
        *(f"CREATE POLICY {policy} ON {table} {clause}" for policy, clause in named.items()),
    ]
    reverse = [
        *(f"DROP POLICY IF EXISTS {policy} ON {table}" for policy in named),
        f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY",
        f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY",
    ]
    return forward, reverse


def owner_reads_sql(table: str) -> tuple[list[str], list[str]]:
    """Let the table's owner read it, and nobody else.

    Forced row-level security binds the owner too, so a helper that runs with the owner's rights would find
    nothing. The migrating role owns the table; the role the server connects with does not.
    """
    policy = _checked(_NAME, f"{_checked(_NAME, table, 'table name')}_owner_read", "policy name")
    reverse = [f"DROP POLICY IF EXISTS {policy} ON {table}"]
    return [f"CREATE POLICY {policy} ON {table} FOR SELECT TO CURRENT_USER USING (true)"], reverse


def owner_adds_sql(table: str) -> tuple[list[str], list[str]]:
    """Let the table's owner add rows, for a table that only a trigger running with the owner's rights fills."""
    policy = _checked(_NAME, f"{_checked(_NAME, table, 'table name')}_owner_add", "policy name")
    reverse = [f"DROP POLICY IF EXISTS {policy} ON {table}"]
    return [f"CREATE POLICY {policy} ON {table} FOR INSERT TO CURRENT_USER WITH CHECK (true)"], reverse


GRANT_TO_READERS = """
DO $$
DECLARE
    reader regrole;
BEGIN
    FOR reader IN
        SELECT DISTINCT entry.grantee::regrole
        FROM pg_class c, aclexplode(c.relacl) entry
        WHERE c.oid = 'public.@TABLE@'::regclass AND entry.privilege_type = 'SELECT' AND entry.grantee <> 0
    LOOP
        EXECUTE format('GRANT EXECUTE ON FUNCTION @SIGNATURE@ TO %s', reader);
    END LOOP;
END;
$$
"""


def restrict_function_sql(signature: str, table: str) -> list[str]:
    """Statements that take a function away from everyone except the roles that may read ``table``.

    A policy runs its functions with the rights of whoever queries, so those roles must keep it.
    """
    _checked(_SIGNATURE, signature, "function signature")
    _checked(_NAME, table, "table name")
    return [
        f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC",
        GRANT_TO_READERS.replace("@TABLE@", table).replace("@SIGNATURE@", signature),
    ]

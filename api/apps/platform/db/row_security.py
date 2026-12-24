"""SQL that puts a table behind row-level security, for use in migrations.

Security is enabled and forced, so it binds the table's owner too. A table without a policy for a command
refuses that command.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from apps.platform.db.append_only import checked_name

SYSTEM = "(SELECT app_is_system())"
SYSTEM_ONLY = f"USING ({SYSTEM}) WITH CHECK ({SYSTEM})"


def row_security_sql(policies: Mapping[str, Sequence[tuple[str, str]]]) -> tuple[list[str], list[str]]:
    """Forward and reverse statements for ``{table: [(policy suffix, rest of CREATE POLICY)]}``."""
    forward: list[str] = []
    reverse: list[str] = []
    for name, rules in policies.items():
        table = checked_name(name)
        named = {checked_name(f"{table}_{suffix}"): rule for suffix, rule in rules}
        forward += [f"CREATE POLICY {policy} ON {table} {rule}" for policy, rule in named.items()]
        forward += [f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY", f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY"]
        reverse = [
            *reverse,
            *(f"DROP POLICY IF EXISTS {policy} ON {table}" for policy in named),
            f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY",
            f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY",
        ]
    return forward, reverse


def text_array(values: Sequence[str]) -> str:
    """``values`` as an SQL array literal."""
    quoted = ", ".join("'" + value.replace("'", "''") + "'" for value in values)
    return f"ARRAY[{quoted}]::text[]"

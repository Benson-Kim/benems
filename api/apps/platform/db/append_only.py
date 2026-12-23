"""SQL for append-only tables, for use in migrations. Run the statements from the migration itself, on the
server database engine only, as the other row-level security migrations do.

Every table made append-only this way gets two triggers, ``<table>_append_only`` for UPDATE and DELETE and
``<table>_no_truncate`` for TRUNCATE, both calling ``app_refuse_change()``. The test setup finds the
``_no_truncate`` triggers by that suffix, because transactional tests empty tables with TRUNCATE.
"""

from __future__ import annotations

import re

NO_TRUNCATE_SUFFIX = "_no_truncate"
_TABLE_NAME = re.compile(r"[a-z_][a-z0-9_]{0,50}")


def _checked(table: str) -> str:
    if not _TABLE_NAME.fullmatch(table):
        raise ValueError(f"Not a plain table name: {table!r}")
    return table


def append_only_sql(table: str) -> tuple[list[str], list[str]]:
    """Forward and reverse statements that make ``table`` refuse UPDATE, DELETE and TRUNCATE."""
    table = _checked(table)
    forward = [
        f"DROP TRIGGER IF EXISTS {table}_append_only ON {table}",
        f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
        "FOR EACH ROW EXECUTE FUNCTION app_refuse_change()",
        f"DROP TRIGGER IF EXISTS {table}{NO_TRUNCATE_SUFFIX} ON {table}",
        f"CREATE TRIGGER {table}{NO_TRUNCATE_SUFFIX} BEFORE TRUNCATE ON {table} "
        "FOR EACH STATEMENT EXECUTE FUNCTION app_refuse_change()",
    ]
    reverse = [
        f"DROP TRIGGER IF EXISTS {table}{NO_TRUNCATE_SUFFIX} ON {table}",
        f"DROP TRIGGER IF EXISTS {table}_append_only ON {table}",
    ]
    return forward, reverse

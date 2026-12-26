"""SQL for append-only tables, for use in migrations. Run the statements from the migration itself, on the
server database engine only, as the other row-level security migrations do.

Every table made append-only this way gets two triggers, ``<table>_append_only`` for UPDATE and DELETE and
``<table>_no_truncate`` for TRUNCATE, both calling ``app_refuse_change()``. The test setup finds the
``_no_truncate`` triggers by that suffix, because transactional tests empty tables with TRUNCATE.

``purgeable_append_only_sql`` is for a table whose rows are kept for a set time only. Its rows never change either,
but the retention purge may delete one that is old enough and about nobody under a legal hold.
"""

from __future__ import annotations

import re

NO_TRUNCATE_SUFFIX = "_no_truncate"
_TABLE_NAME = re.compile(r"[a-z_][a-z0-9_]{0,50}")
_KIND = re.compile(r"[a-z][a-z_]{0,31}")
# Set to "on" by the purge, for its own transaction only.
RETENTION_PURGE_SETTING = "app.retention_purge"

# Its arguments: the column that starts the time, the days a row is kept, and, where rows are about a person, the
# kind of person and the column with their id.
REFUSE_UNLESS_RETENTION_PURGE = (
    [
        """
        CREATE OR REPLACE FUNCTION app_refuse_change_unless_retention_purge() RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog, public, pg_temp
        AS $$
        DECLARE
            kept jsonb;
        BEGIN
            IF TG_OP = 'DELETE' AND public.app_is_system()
                AND COALESCE(current_setting('app.retention_purge', true), '') = 'on'
            THEN
                kept := to_jsonb(OLD);
                IF (kept ->> TG_ARGV[0])::timestamptz <= now() - make_interval(days => TG_ARGV[1]::integer)
                    AND (TG_NARGS < 4 OR NOT EXISTS (
                        SELECT 1 FROM public.retention_legalhold h
                        WHERE h.released_at IS NULL
                          AND h.subject_kind = TG_ARGV[2]
                          AND h.subject_id = NULLIF(kept ->> TG_ARGV[3], '')::uuid
                    ))
                THEN
                    RETURN OLD;
                END IF;
            END IF;
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = '42501';
        END;
        $$
        """
    ],
    ["DROP FUNCTION IF EXISTS app_refuse_change_unless_retention_purge()"],
)


def _checked(table: str) -> str:
    if not _TABLE_NAME.fullmatch(table):
        raise ValueError(f"Not a plain table name: {table!r}")
    return table


def append_only_sql(table: str) -> tuple[list[str], list[str]]:
    """Forward and reverse statements that make ``table`` refuse UPDATE, DELETE and TRUNCATE."""
    table = _checked(table)
    forward = [
        f"CREATE OR REPLACE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
        "FOR EACH ROW EXECUTE FUNCTION app_refuse_change()",
        f"CREATE OR REPLACE TRIGGER {table}{NO_TRUNCATE_SUFFIX} BEFORE TRUNCATE ON {table} "
        "FOR EACH STATEMENT EXECUTE FUNCTION app_refuse_change()",
    ]
    reverse = [
        f"DROP TRIGGER IF EXISTS {table}{NO_TRUNCATE_SUFFIX} ON {table}",
        f"DROP TRIGGER IF EXISTS {table}_append_only ON {table}",
    ]
    return forward, reverse


def purgeable_append_only_sql(
    table: str, *, since: str, days: int, about: tuple[str, str] | None = None
) -> tuple[list[str], list[str]]:
    """Forward and reverse statements that make ``table`` refuse UPDATE and TRUNCATE always, and DELETE unless the
    retention purge removes a row whose ``since`` is more than ``days`` ago. ``about`` is the kind of person rows
    belong to and the column with their id; a row about someone under a legal hold stays."""
    table = _checked(table)
    if days < 1:
        raise ValueError("Keep rows for at least a day.")
    arguments = [_checked(since), str(days)]
    if about is not None:
        kind, column = about
        if not _KIND.fullmatch(kind):
            raise ValueError(f"Not a kind of person: {kind!r}")
        arguments += [kind, _checked(column)]
    listed = ", ".join(f"'{argument}'" for argument in arguments)
    forward = [
        f"CREATE OR REPLACE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
        f"FOR EACH ROW EXECUTE FUNCTION app_refuse_change_unless_retention_purge({listed})",
        f"CREATE OR REPLACE TRIGGER {table}{NO_TRUNCATE_SUFFIX} BEFORE TRUNCATE ON {table} "
        "FOR EACH STATEMENT EXECUTE FUNCTION app_refuse_change_unless_retention_purge()",
    ]
    return forward, append_only_sql(table)[1]

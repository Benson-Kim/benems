"""SQL functions that read past the caller's own access, for use in migrations.

They run with the rights of whoever owns the tables. pg_temp comes last in the search path, so a temporary table can
never stand in for a real one. Nobody may call them by default; ``restrict_function_sql`` gives a lookup to the roles
whose policies use it, and a trigger fires whoever may call its function.
"""

from __future__ import annotations

from django.db import DatabaseError

REFUSED = "42501"
_HEADER = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"


def lookup_sql(name: str, returns: str, query: str) -> str:
    """A lookup without arguments. The owner must be allowed to read the tables in ``query``."""
    return f"""
    CREATE OR REPLACE FUNCTION {name}() RETURNS {returns}
    LANGUAGE sql STABLE {_HEADER} AS $$
        {query}
    $$
    """


def guard_sql(name: str, variables: str, body: str) -> list[str]:
    """A row trigger. ``body`` raises to refuse the row, and may change NEW.

    A rule must count rows the caller may not see, so it switches app.is_system on for itself and hands the caller's
    setting back."""
    return [
        f"""
    CREATE OR REPLACE FUNCTION {name}() RETURNS trigger
    LANGUAGE plpgsql {_HEADER} AS $$
    DECLARE
        caller_system text := COALESCE(current_setting('app.is_system', true), '');
        {variables}
    BEGIN
        PERFORM set_config('app.is_system', 'on', true);
        {body}
        PERFORM set_config('app.is_system', caller_system, true);
        RETURN NEW;
    END;
    $$
    """,
        f"REVOKE ALL ON FUNCTION {name}() FROM PUBLIC",
    ]


def refuse_if_sql(name: str) -> str:
    """``name(broken, rule)`` raises when ``broken`` is true or unknown."""
    return f"""
    CREATE OR REPLACE FUNCTION {name}(broken boolean, rule text) RETURNS void
    LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, public, pg_temp AS $$
    BEGIN
        IF COALESCE(broken, true) THEN
            RAISE EXCEPTION '%', rule USING ERRCODE = '42501';
        END IF;
    END;
    $$
    """


def refused_by_guard(error: DatabaseError) -> bool:
    return getattr(error.__cause__, "sqlstate", None) == REFUSED

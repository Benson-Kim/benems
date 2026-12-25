"""SQL functions that read past the caller's own access, for use in migrations.

A rule or a trigger must count rows the caller may not see, and the tables force row-level security on their owner
too. So these functions switch app.is_system on for themselves and hand the caller's setting back. pg_temp comes
last in the search path, so a temporary table can never stand in for a real one.
"""

from __future__ import annotations

_HEADER = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"


def reading_helper_sql(name: str, returns: str, body: str) -> str:
    """A lookup without arguments. ``body`` sets ``found``; ``caller_system`` holds the caller's setting."""
    return f"""
    CREATE OR REPLACE FUNCTION {name}() RETURNS {returns}
    LANGUAGE plpgsql STABLE {_HEADER} AS $$
    DECLARE
        caller_system text := COALESCE(current_setting('app.is_system', true), '');
        found {returns};
    BEGIN
        PERFORM set_config('app.is_system', 'on', true);
        {body}
        PERFORM set_config('app.is_system', caller_system, true);
        RETURN found;
    END;
    $$
    """


def guard_sql(name: str, variables: str, body: str) -> str:
    """A row trigger. ``body`` raises to refuse the row, and may change NEW."""
    return f"""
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
    """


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

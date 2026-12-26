"""Follow an event grant to its retreats with the owner's rights instead of the caller's.

The lookup opens no system context, so nothing the caller runs beside it gains any access.
"""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.row_policies import owner_reads_sql, restrict_function_sql

SIGNATURE = "app_retreats_under(text, uuid[])"
OWNER_FORWARD, OWNER_REVERSE = owner_reads_sql("identity_scopenode")

FORWARD_SQL = [
    *OWNER_FORWARD,
    """
    CREATE OR REPLACE FUNCTION app_retreats_under(target_kind text, event_ids uuid[])
    RETURNS uuid[]
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path = pg_catalog, public, pg_temp
    AS $$
        SELECT COALESCE(array_agg(n.id), '{}'::uuid[])
        FROM public.identity_scopenode n
        WHERE target_kind IN ('RETREAT_DAY', 'RETREAT_SESSION')
          AND n.kind = target_kind AND n.parent_id = ANY (event_ids)
    $$
    """,
    *restrict_function_sql(SIGNATURE, "identity_scopenode"),
]
REVERSE_SQL = [
    """
    CREATE OR REPLACE FUNCTION app_retreats_under(target_kind text, event_ids uuid[])
    RETURNS uuid[]
    LANGUAGE plpgsql STABLE SECURITY INVOKER
    SET search_path = pg_catalog, public
    AS $$
    DECLARE
        caller_system text := COALESCE(current_setting('app.is_system', true), '');
        found uuid[];
    BEGIN
        IF target_kind NOT IN ('RETREAT_DAY', 'RETREAT_SESSION') OR cardinality(event_ids) = 0 THEN
            RETURN '{}'::uuid[];
        END IF;
        PERFORM set_config('app.is_system', 'on', true);
        SELECT COALESCE(array_agg(n.id), '{}'::uuid[]) INTO found
        FROM identity_scopenode n
        WHERE n.kind = target_kind AND n.parent_id = ANY (event_ids);
        PERFORM set_config('app.is_system', caller_system, true);
        RETURN found;
    END;
    $$
    """,
    f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO PUBLIC",
    *OWNER_REVERSE,
]


def _run(schema_editor: BaseDatabaseSchemaEditor, statements: list[str]) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in statements:
        schema_editor.execute(statement, params=None)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, FORWARD_SQL)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, REVERSE_SQL)


class Migration(migrations.Migration):
    dependencies = [("identity", "0010_idempotency_needs_usable_account")]

    operations = [migrations.RunPython(forward, reverse)]

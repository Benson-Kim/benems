"""Audit events about safeguarding stay closed to everyone not cleared for it, whatever policy opens the others.

The policy is restrictive: it narrows every other read policy of the table, those added later included.
"""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.row_policies import restrict_function_sql

CLEARED = "app_is_safeguarding_cleared()"

FORWARD_SQL = [
    """
    CREATE FUNCTION app_is_safeguarding_cleared() RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT EXISTS (
            SELECT 1
            FROM public.identity_rolegrant chosen
            CROSS JOIN LATERAL public.app_live_grant_rows(ARRAY[chosen.role::text]) g
            WHERE chosen.id = public.app_active_grant_id()
              AND (g.has_safeguarding_grant OR g.role = 'Safeguarding focal point')
        )
    $$
    """,
    *restrict_function_sql(CLEARED, "identity_rolegrant"),
    """
    CREATE POLICY platform_auditevent_safeguarding ON platform_auditevent AS RESTRICTIVE FOR SELECT USING (
        (SELECT app_is_system())
        OR metadata ->> 'sensitivity' IS DISTINCT FROM 'safeguarding'
        OR (SELECT app_is_safeguarding_cleared())
    )
    """,
]
REVERSE_SQL = [
    "DROP POLICY IF EXISTS platform_auditevent_safeguarding ON platform_auditevent",
    "DROP FUNCTION IF EXISTS app_is_safeguarding_cleared()",
]


def _run(schema_editor: BaseDatabaseSchemaEditor, statements: list[str]) -> None:
    if schema_editor.connection.vendor == "postgresql":
        for statement in statements:
            schema_editor.execute(statement, params=None)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, FORWARD_SQL)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, REVERSE_SQL)


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0013_active_grant_checks"),
        ("platform", "0009_idempotency_bound_to_access"),
    ]

    operations = [migrations.RunPython(forward, reverse)]

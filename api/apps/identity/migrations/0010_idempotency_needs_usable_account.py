"""Stored responses are open only to an account that may still act: active, and with no recovery pending."""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

FORWARD_SQL = [
    """
    CREATE OR REPLACE FUNCTION app_actor_is_usable() RETURNS boolean
    LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT EXISTS (
            SELECT 1 FROM identity_appuser u
            WHERE u.id = app_actor_id() AND u.is_active AND u.deactivated_at IS NULL AND NOT u.recovery_pending
        )
    $$
    """,
    """
    ALTER POLICY platform_idempotencyrecord_actor ON platform_idempotencyrecord
    USING ((SELECT app_is_system()) OR (actor_id = (SELECT app_actor_id()) AND (SELECT app_actor_is_usable())))
    WITH CHECK ((SELECT app_is_system()) OR (actor_id = (SELECT app_actor_id()) AND (SELECT app_actor_is_usable())))
    """,
]
REVERSE_SQL = [
    """
    ALTER POLICY platform_idempotencyrecord_actor ON platform_idempotencyrecord
    USING (app_is_system() OR actor_id = app_actor_id())
    WITH CHECK (app_is_system() OR actor_id = app_actor_id())
    """,
    "DROP FUNCTION IF EXISTS app_actor_is_usable()",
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
    dependencies = [
        ("identity", "0009_graduate_scope_type"),
        ("platform", "0006_restore_controls_and_system_tables"),
    ]

    operations = [migrations.RunPython(forward, reverse)]

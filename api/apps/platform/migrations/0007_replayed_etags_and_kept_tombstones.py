"""Stored responses keep their ETag for replays, and restore tombstones can be neither removed nor rewritten:
only the time of the last replay may change."""

from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

FORWARD_SQL = [
    # Compared as whole rows, so a column added later is protected without another migration.
    """
    CREATE TRIGGER platform_restoretombstone_unchanged BEFORE UPDATE ON platform_restoretombstone
    FOR EACH ROW WHEN (to_jsonb(OLD) - 'replayed_at' IS DISTINCT FROM to_jsonb(NEW) - 'replayed_at')
    EXECUTE FUNCTION app_refuse_change()
    """,
    """
    CREATE TRIGGER platform_restoretombstone_no_delete BEFORE DELETE ON platform_restoretombstone
    FOR EACH ROW EXECUTE FUNCTION app_refuse_change()
    """,
    """
    CREATE TRIGGER platform_restoretombstone_no_truncate BEFORE TRUNCATE ON platform_restoretombstone
    FOR EACH STATEMENT EXECUTE FUNCTION app_refuse_change()
    """,
]
REVERSE_SQL = [
    "DROP TRIGGER IF EXISTS platform_restoretombstone_no_truncate ON platform_restoretombstone",
    "DROP TRIGGER IF EXISTS platform_restoretombstone_no_delete ON platform_restoretombstone",
    "DROP TRIGGER IF EXISTS platform_restoretombstone_unchanged ON platform_restoretombstone",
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
    dependencies = [("platform", "0006_restore_controls_and_system_tables")]

    operations = [
        migrations.AddField(
            model_name="idempotencyrecord",
            name="etag",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
        migrations.RunPython(forward, reverse),
    ]

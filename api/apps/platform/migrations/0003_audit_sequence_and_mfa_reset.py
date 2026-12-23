"""Audit events gain a chain sequence; TRUNCATE joins UPDATE and DELETE as refused on the audit table;
restore tombstones can record an MFA reset."""

from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

FORWARD_SQL = [
    "DROP TRIGGER IF EXISTS platform_auditevent_no_truncate ON platform_auditevent",
    """
    CREATE TRIGGER platform_auditevent_no_truncate
    BEFORE TRUNCATE ON platform_auditevent
    FOR EACH STATEMENT EXECUTE FUNCTION platform_auditevent_worm_guard()
    """,
]
REVERSE_SQL = ["DROP TRIGGER IF EXISTS platform_auditevent_no_truncate ON platform_auditevent"]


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
    dependencies = [("platform", "0002_rls_worm_and_cache")]

    operations = [
        migrations.AddField(
            model_name="auditevent",
            name="sequence",
            field=models.BigIntegerField(editable=False, null=True, unique=True),
        ),
        migrations.AlterField(
            model_name="restoretombstone",
            name="control_type",
            field=models.CharField(
                choices=[
                    ("user_deactivated", "User deactivated"),
                    ("grant_revoked", "Grant revoked"),
                    ("session_revoked", "Session revoked"),
                    ("mfa_reset", "MFA reset"),
                ],
                max_length=32,
            ),
        ),
        migrations.RunPython(forward, reverse),
    ]

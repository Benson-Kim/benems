"""Revoked invitations as a restore control, sent messages without tokens, an index to purge old rate-limit
windows, the shared cache table closed to everyone but the system, and helper functions that resolve names
only in the system catalogue, whatever search_path the caller has set."""

from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

HELPERS = ("app_actor_id()", "app_is_system()", "platform_auditevent_worm_guard()", "app_refuse_change()")

FORWARD_SQL = [
    *(f"ALTER FUNCTION {helper} SET search_path = pg_catalog" for helper in HELPERS),
    "ALTER TABLE platform_cache ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE platform_cache FORCE ROW LEVEL SECURITY",
    """
    CREATE POLICY platform_cache_system ON platform_cache
    USING (app_is_system()) WITH CHECK (app_is_system())
    """,
]
REVERSE_SQL = [
    "DROP POLICY IF EXISTS platform_cache_system ON platform_cache",
    "ALTER TABLE platform_cache NO FORCE ROW LEVEL SECURITY",
    "ALTER TABLE platform_cache DISABLE ROW LEVEL SECURITY",
    *(f"ALTER FUNCTION {helper} RESET search_path" for helper in HELPERS),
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
    dependencies = [("platform", "0005_generic_append_only_guard")]

    operations = [
        migrations.AlterField(
            model_name="restoretombstone",
            name="control_type",
            field=models.CharField(
                choices=[
                    ("user_deactivated", "User deactivated"),
                    ("grant_revoked", "Grant revoked"),
                    ("session_revoked", "Session revoked"),
                    ("mfa_reset", "MFA reset"),
                    ("invitation_revoked", "Invitation revoked"),
                ],
                max_length=32,
            ),
        ),
        migrations.AddIndex(
            model_name="ratelimitbucket",
            index=models.Index(fields=["window_start"], name="platform_ratelimit_window_idx"),
        ),
        migrations.AddConstraint(
            model_name="outboxmessage",
            constraint=models.CheckConstraint(
                condition=~models.Q(status="sent") | ~models.Q(payload__has_key="sealed_token"),
                name="platform_outbox_sent_without_token",
            ),
        ),
        migrations.RunPython(forward, reverse),
    ]

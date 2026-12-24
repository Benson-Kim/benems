"""Restore controls gain what a copy outside the database needs, and the guard on them learns two exceptions:
the time a control was copied may be set once, and an erasure may empty the reason a person typed."""

from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

# Compared as whole rows, so a column added later is protected without another migration.
FORWARD_SQL = """
    CREATE OR REPLACE TRIGGER platform_restoretombstone_unchanged BEFORE UPDATE ON platform_restoretombstone
    FOR EACH ROW WHEN (
        to_jsonb(OLD) - ARRAY['replayed_at', 'exported_at', 'reason']
            IS DISTINCT FROM to_jsonb(NEW) - ARRAY['replayed_at', 'exported_at', 'reason']
        OR (NEW.reason <> OLD.reason AND NEW.reason <> '')
        OR (OLD.exported_at IS NOT NULL AND NEW.exported_at IS DISTINCT FROM OLD.exported_at)
    )
    EXECUTE FUNCTION app_refuse_change()
"""
REVERSE_SQL = """
    CREATE OR REPLACE TRIGGER platform_restoretombstone_unchanged BEFORE UPDATE ON platform_restoretombstone
    FOR EACH ROW WHEN (to_jsonb(OLD) - 'replayed_at' IS DISTINCT FROM to_jsonb(NEW) - 'replayed_at')
    EXECUTE FUNCTION app_refuse_change()
"""


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(FORWARD_SQL, params=None)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(REVERSE_SQL, params=None)


class Migration(migrations.Migration):
    dependencies = [
        ("platform", "0007_replayed_etags_and_kept_tombstones"),
    ]

    operations = [
        migrations.AddField(
            model_name="restoretombstone",
            name="exported_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="restoretombstone",
            name="target_kind",
            field=models.CharField(blank=True, max_length=32),
        ),
        migrations.AddField(
            model_name="restoretombstone",
            name="details",
            field=models.JSONField(blank=True, default=list),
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
                    ("invitation_revoked", "Invitation revoked"),
                    ("authenticator_removed", "Authenticator removed"),
                    ("account_held", "Account held"),
                    ("account_released", "Account released"),
                    ("legal_hold_placed", "Legal hold placed"),
                    ("legal_hold_released", "Legal hold released"),
                    ("subject_erased", "Personal data erased"),
                ],
                max_length=32,
            ),
        ),
        migrations.AddIndex(
            model_name="restoretombstone",
            index=models.Index(
                condition=models.Q(("exported_at__isnull", True)),
                fields=["applied_at"],
                name="platform_tombstone_unexported",
            ),
        ),
        migrations.RunPython(forward, reverse),
    ]

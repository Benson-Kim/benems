from django.conf import settings
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps
from django.db.models import F

import apps.retention.hold_keys
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction


def stop_erasures_already_held(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """An erasure waiting beside an open hold would otherwise be tried, and fail, at every run."""
    holds = apps.get_model("retention", "LegalHold").objects.filter(released_at__isnull=True)
    erasures = apps.get_model("retention", "ErasureRequest").objects.filter(status__in=["requested", "approved"])
    with rls_transaction(SYSTEM_CONTEXT, using=schema_editor.connection.alias):
        for kind, subject_id in list(holds.values_list("subject_kind", "subject_id")):
            erasures.filter(subject_kind=kind, subject_id=subject_id).update(
                previous_open_status=F("status"), status="blocked_by_legal_hold"
            )


def let_them_wait_again(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    blocked = apps.get_model("retention", "ErasureRequest").objects.filter(status="blocked_by_legal_hold")
    with rls_transaction(SYSTEM_CONTEXT, using=schema_editor.connection.alias):
        blocked.update(status=F("previous_open_status"))


class Migration(migrations.Migration):
    dependencies = [
        ("retention", "0002_row_security"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="erasurerequest",
            name="retention_erasure_decision_recorded",
        ),
        migrations.RemoveConstraint(
            model_name="erasurerequest",
            name="retention_erasure_one_open",
        ),
        migrations.RemoveConstraint(
            model_name="legalhold",
            name="retention_hold_one_open",
        ),
        migrations.AddField(
            model_name="erasurerequest",
            name="previous_open_status",
            field=models.CharField(blank=True, default="", max_length=16),
        ),
        migrations.AddField(
            model_name="legalhold",
            name="hold_origin",
            field=models.CharField(
                choices=[
                    ("manual", "Placed by hand"),
                    ("statutory_award", "Accounts the law says to keep"),
                    ("safeguarding", "Safeguarding"),
                ],
                default="manual",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="legalhold",
            name="hold_scope_key",
            field=models.CharField(default=apps.retention.hold_keys.manual_hold_key, editable=False, max_length=64),
        ),
        migrations.AddField(
            model_name="legalhold",
            name="retain_until",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="erasurerequest",
            name="status",
            field=models.CharField(
                choices=[
                    ("requested", "Requested"),
                    ("approved", "Approved"),
                    ("recorded", "Recorded"),
                    ("completed", "Completed"),
                    ("rejected", "Rejected"),
                    ("blocked_by_legal_hold", "Blocked by a legal hold"),
                ],
                default="requested",
                max_length=32,
            ),
        ),
        migrations.AddConstraint(
            model_name="erasurerequest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("status__in", ["requested", "rejected"]),
                    models.Q(("previous_open_status", "requested"), ("status", "blocked_by_legal_hold")),
                    ("decided_by__isnull", False),
                    _connector="OR",
                ),
                name="retention_erasure_decision_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="erasurerequest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("previous_open_status__in", ["requested", "approved"]),
                    models.Q(
                        ("previous_open_status", ""), models.Q(("status", "blocked_by_legal_hold"), _negated=True)
                    ),
                    _connector="OR",
                ),
                name="retention_erasure_block_remembers",
            ),
        ),
        migrations.AddConstraint(
            model_name="erasurerequest",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status__in", ["requested", "approved", "recorded", "blocked_by_legal_hold"])),
                fields=("subject_kind", "subject_id"),
                name="retention_erasure_one_open",
            ),
        ),
        migrations.AddConstraint(
            model_name="legalhold",
            constraint=models.UniqueConstraint(
                condition=models.Q(("released_at__isnull", True)),
                fields=("subject_kind", "subject_id", "hold_scope_key"),
                name="retention_hold_one_open_per_scope",
            ),
        ),
        migrations.RunPython(stop_erasures_already_held, let_them_wait_again),
    ]

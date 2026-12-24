import uuid

import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="ReadBudget",
            fields=[
                ("actor_id", models.UUIDField(primary_key=True, serialize=False)),
                ("last_read_at", models.DateTimeField()),
                ("blocked_at", models.DateTimeField(blank=True, null=True)),
                (
                    "blocked_window",
                    models.CharField(blank=True, choices=[("hour", "Hour"), ("day", "Day")], max_length=8),
                ),
                ("hour_restarted_at", models.DateTimeField(blank=True, null=True)),
                ("day_restarted_at", models.DateTimeField(blank=True, null=True)),
            ],
        ),
        migrations.CreateModel(
            name="TrapRecord",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("digest", models.CharField(max_length=64, unique=True)),
                ("placement", models.CharField(max_length=200)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("retired_at", models.DateTimeField(blank=True, null=True)),
            ],
        ),
        migrations.CreateModel(
            name="AuditSeal",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("lineage", models.PositiveIntegerField()),
                ("batch_number", models.PositiveBigIntegerField()),
                ("first_sequence", models.BigIntegerField()),
                ("last_sequence", models.BigIntegerField()),
                ("last_event_hash", models.CharField(max_length=64)),
                ("manifest_sha256", models.CharField(max_length=64, unique=True)),
                ("envelope", models.TextField()),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("shipped_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("batch_number",), name="detection_seal_unique_batch"),
                    models.UniqueConstraint(fields=("first_sequence",), name="detection_seal_unique_start"),
                    models.CheckConstraint(
                        condition=models.Q(("last_sequence__gte", models.F("first_sequence"))),
                        name="detection_seal_sequence_order",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="ReadMark",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("actor_id", models.UUIDField()),
                ("record_id", models.UUIDField()),
                ("last_read_at", models.DateTimeField()),
            ],
            options={
                "indexes": [models.Index(fields=["actor_id", "last_read_at"], name="detection_readmark_window")],
                "constraints": [
                    models.UniqueConstraint(fields=("actor_id", "record_id"), name="detection_readmark_unique")
                ],
            },
        ),
        migrations.CreateModel(
            name="TrapHit",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("user_id", models.UUIDField()),
                ("session_key_hash", models.CharField(max_length=64)),
                (
                    "response",
                    models.CharField(
                        choices=[("hold_account", "Hold the account"), ("end_session", "End the session")],
                        max_length=16,
                    ),
                ),
                ("request_id", models.CharField(blank=True, max_length=64)),
                ("occurred_at", models.DateTimeField()),
                ("handled_at", models.DateTimeField(blank=True, null=True)),
                (
                    "trap",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="hits", to="detection.traprecord"
                    ),
                ),
            ],
            options={
                "indexes": [
                    models.Index(
                        condition=models.Q(("handled_at__isnull", True)),
                        fields=["user_id"],
                        name="detection_traphit_open",
                    )
                ],
            },
        ),
    ]

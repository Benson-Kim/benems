import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Export",
            fields=[
                ("status", models.CharField(max_length=24)),
                ("attempts", models.PositiveSmallIntegerField(default=0)),
                ("queued_at", models.DateTimeField(blank=True, null=True)),
                ("next_attempt_at", models.DateTimeField(blank=True, null=True)),
                ("waiting_since", models.DateTimeField(blank=True, null=True)),
                ("lease_token", models.UUIDField(blank=True, null=True)),
                ("lease_expires_at", models.DateTimeField(blank=True, null=True)),
                ("output_key", models.CharField(blank=True, max_length=64)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("dataset", models.CharField(max_length=64)),
                ("dataset_label", models.CharField(max_length=128)),
                ("columns", models.JSONField()),
                ("format", models.CharField(choices=[("csv", "csv"), ("json", "json"), ("pdf", "pdf")], max_length=8)),
                ("purpose", models.TextField()),
                (
                    "sensitivity",
                    models.CharField(
                        choices=[
                            ("none", "none"),
                            ("personal", "personal"),
                            ("sensitive", "sensitive"),
                            ("safeguarding", "safeguarding"),
                        ],
                        max_length=16,
                    ),
                ),
                ("row_count", models.PositiveIntegerField()),
                ("personal_records", models.PositiveIntegerField()),
                ("approval_required", models.BooleanField()),
                ("decision_note", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("decided_at", models.DateTimeField(blank=True, null=True)),
                ("expires_at", models.DateTimeField()),
                ("file_size", models.PositiveIntegerField(blank=True, null=True)),
                ("download_count", models.PositiveIntegerField(default=0)),
                (
                    "approved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="exports_approved",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "declined_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="exports_declined",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "requested_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="exports_requested",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="ExportRows",
            fields=[
                (
                    "export",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        primary_key=True,
                        related_name="frozen",
                        serialize=False,
                        to="exports.export",
                    ),
                ),
                ("rows", models.JSONField()),
            ],
        ),
        migrations.CreateModel(
            name="ExportScope",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "scope_type",
                    models.CharField(
                        choices=[
                            ("ORGANIZATION", "Organization"),
                            ("EVENT", "Event"),
                            ("SCHOOL", "School"),
                            ("RETREAT_DAY", "Retreat day"),
                            ("RETREAT_SESSION", "Retreat session"),
                        ],
                        max_length=32,
                    ),
                ),
                ("scope_id", models.UUIDField(blank=True, null=True)),
                (
                    "export",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="scopes", to="exports.export"
                    ),
                ),
            ],
        ),
        migrations.AddIndex(
            model_name="export",
            index=models.Index(fields=["status", "next_attempt_at"], name="exports_queue_idx"),
        ),
        migrations.AddIndex(
            model_name="export",
            index=models.Index(fields=["requested_by", "created_at"], name="exports_requester_idx"),
        ),
        migrations.AddIndex(
            model_name="export",
            index=models.Index(fields=["status", "expires_at"], name="exports_expiry_idx"),
        ),
        migrations.AddConstraint(
            model_name="export",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("approved_by__isnull", True),
                        models.Q(("approved_by", models.F("requested_by")), _negated=True),
                        _connector="OR",
                    ),
                    models.Q(
                        ("declined_by__isnull", True),
                        models.Q(("declined_by", models.F("requested_by")), _negated=True),
                        _connector="OR",
                    ),
                ),
                name="exports_export_no_self_decision",
            ),
        ),
        migrations.AddConstraint(
            model_name="export",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("approval_required", True),
                    models.Q(("personal_records__lte", 100), ("sensitivity__in", ["none", "personal"])),
                    _connector="OR",
                ),
                name="exports_export_large_or_sensitive_needs_approval",
            ),
        ),
        migrations.AddConstraint(
            model_name="export",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("approval_required", False),
                    ("approved_by__isnull", False),
                    models.Q(("status__in", ["queued", "processing", "ready"]), _negated=True),
                    _connector="OR",
                ),
                name="exports_export_not_written_before_approval",
            ),
        ),
        migrations.AddConstraint(
            model_name="export",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "ready"), _negated=True),
                    models.Q(models.Q(("output_key", ""), _negated=True), ("file_size__isnull", False)),
                    _connector="OR",
                ),
                name="exports_export_ready_has_a_file",
            ),
        ),
        migrations.AddConstraint(
            model_name="export",
            constraint=models.CheckConstraint(
                condition=models.Q(("sensitivity__in", ["none", "personal", "sensitive", "safeguarding"])),
                name="exports_export_known_sensitivity",
            ),
        ),
        migrations.AddConstraint(
            model_name="exportscope",
            constraint=models.UniqueConstraint(
                fields=("export", "scope_type", "scope_id"), name="exports_scope_once", nulls_distinct=False
            ),
        ),
    ]

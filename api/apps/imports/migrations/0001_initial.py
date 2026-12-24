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
            name="ImportBatch",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("kind", models.CharField(max_length=32)),
                ("source", models.CharField(max_length=64)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("staged", "Staged"),
                            ("previewed", "Previewed"),
                            ("committed", "Committed"),
                            ("discarded", "Discarded"),
                        ],
                        default="staged",
                        max_length=16,
                    ),
                ),
                ("row_count", models.PositiveIntegerField(default=0)),
                ("preview_digest", models.CharField(blank=True, max_length=64)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("previewed_at", models.DateTimeField(blank=True, null=True)),
                ("closed_at", models.DateTimeField(blank=True, null=True)),
                ("cleared_at", models.DateTimeField(blank=True, null=True)),
                (
                    "committed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="imports_committed",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "uploaded_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="imports_uploaded",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="ImportRow",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("row_number", models.PositiveIntegerField()),
                ("source_key", models.CharField(blank=True, max_length=128)),
                ("key_digest", models.CharField(blank=True, max_length=64)),
                ("values", models.JSONField(blank=True, default=dict)),
                ("cleaned_fields", models.JSONField(blank=True, default=list)),
                ("errors", models.JSONField(blank=True, default=list)),
                (
                    "action",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("create", "Create"),
                            ("update", "Update"),
                            ("link", "Link to an existing record"),
                            ("unchanged", "Unchanged"),
                            ("invalid", "Invalid"),
                        ],
                        default="pending",
                        max_length=16,
                    ),
                ),
                ("target_id", models.UUIDField(blank=True, null=True)),
                (
                    "batch",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="rows", to="imports.importbatch"
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="SourceIdentity",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("kind", models.CharField(max_length=32)),
                ("source", models.CharField(max_length=64)),
                ("key_digest", models.CharField(max_length=64)),
                ("target_id", models.UUIDField()),
                ("erased", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "batch",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="identities",
                        to="imports.importbatch",
                    ),
                ),
            ],
            options={
                "verbose_name_plural": "source identities",
            },
        ),
        migrations.AddIndex(
            model_name="importbatch",
            index=models.Index(fields=["-created_at", "-id"], name="imports_batch_newest"),
        ),
        migrations.AddConstraint(
            model_name="importbatch",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("committed_by__isnull", True),
                    models.Q(("committed_by", models.F("uploaded_by")), _negated=True),
                    _connector="OR",
                ),
                name="imports_batch_two_people",
            ),
        ),
        migrations.AddConstraint(
            model_name="importbatch",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "committed"), _negated=True),
                    models.Q(("closed_at__isnull", False), ("committed_by__isnull", False)),
                    _connector="OR",
                ),
                name="imports_batch_commit_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="importbatch",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status__in", ["previewed", "committed"]), _negated=True),
                    models.Q(("preview_digest", ""), _negated=True),
                    _connector="OR",
                ),
                name="imports_batch_previewed_first",
            ),
        ),
        migrations.AddIndex(
            model_name="importrow",
            index=models.Index(fields=["target_id"], name="imports_row_target"),
        ),
        migrations.AddIndex(
            model_name="importrow",
            index=models.Index(fields=["key_digest"], name="imports_row_key"),
        ),
        migrations.AddConstraint(
            model_name="importrow",
            constraint=models.UniqueConstraint(fields=("batch", "row_number"), name="imports_row_unique_number"),
        ),
        migrations.AddIndex(
            model_name="sourceidentity",
            index=models.Index(fields=["target_id"], name="imports_identity_target"),
        ),
        migrations.AddConstraint(
            model_name="sourceidentity",
            constraint=models.UniqueConstraint(
                fields=("kind", "source", "key_digest"), name="imports_identity_unique_key"
            ),
        ),
    ]

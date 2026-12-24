import datetime
import uuid

import django.db.models.deletion
import django.db.models.expressions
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
            name="Document",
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
                (
                    "purpose",
                    models.CharField(
                        choices=[
                            ("report_card", "report_card"),
                            ("beneficiary_file", "beneficiary_file"),
                            ("receipt", "receipt"),
                            ("support_case", "support_case"),
                        ],
                        max_length=32,
                    ),
                ),
                ("subject_type", models.CharField(blank=True, max_length=32)),
                ("subject_id", models.UUIDField(blank=True, null=True)),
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
                ("file_name", models.CharField(max_length=128)),
                (
                    "kind",
                    models.CharField(
                        blank=True,
                        choices=[("pdf", "pdf"), ("jpeg", "jpeg"), ("png", "png"), ("webp", "webp")],
                        max_length=8,
                    ),
                ),
                (
                    "refusal",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("unsupported_type", "unsupported_type"),
                            ("mixed_content", "mixed_content"),
                            ("malware_found", "malware_found"),
                            ("damaged_file", "damaged_file"),
                            ("too_many_pixels", "too_many_pixels"),
                            ("animated_image", "animated_image"),
                            ("password_protected", "password_protected"),
                            ("too_complex", "too_complex"),
                            ("unsafe_structure", "unsafe_structure"),
                            ("too_large_after_cleaning", "too_large_after_cleaning"),
                        ],
                        max_length=32,
                    ),
                ),
                ("quarantine_key", models.CharField(blank=True, max_length=64)),
                ("original_sha256", models.CharField(blank=True, max_length=64)),
                ("original_size", models.PositiveIntegerField(blank=True, null=True)),
                ("clean_size", models.PositiveIntegerField(blank=True, null=True)),
                ("upload_token", models.UUIDField(blank=True, null=True)),
                ("upload_started_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("available_at", models.DateTimeField(blank=True, null=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="documents_added",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="DownloadToken",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("token_hash", models.CharField(max_length=64, unique=True)),
                ("session_key_hash", models.CharField(max_length=64)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("expires_at", models.DateTimeField()),
                ("consumed_at", models.DateTimeField(blank=True, null=True)),
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "document",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="download_tokens",
                        to="documents.document",
                    ),
                ),
            ],
        ),
        migrations.AddIndex(
            model_name="document",
            index=models.Index(fields=["status", "next_attempt_at"], name="documents_queue_idx"),
        ),
        migrations.AddIndex(
            model_name="document",
            index=models.Index(fields=["scope_type", "scope_id", "created_at"], name="documents_scope_idx"),
        ),
        migrations.AddIndex(
            model_name="document",
            index=models.Index(fields=["subject_type", "subject_id"], name="documents_subject_idx"),
        ),
        migrations.AddConstraint(
            model_name="document",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("scope_id__isnull", True), ("scope_type", "ORGANIZATION")),
                    models.Q(models.Q(("scope_type", "ORGANIZATION"), _negated=True), ("scope_id__isnull", False)),
                    _connector="OR",
                ),
                name="documents_document_scope_registered",
            ),
        ),
        migrations.AddConstraint(
            model_name="document",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("subject_id__isnull", True), ("subject_type", "")),
                    models.Q(models.Q(("subject_type", ""), _negated=True), ("subject_id__isnull", False)),
                    _connector="OR",
                ),
                name="documents_document_subject_complete",
            ),
        ),
        migrations.AddConstraint(
            model_name="document",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "available"), _negated=True),
                    models.Q(
                        ("available_at__isnull", False),
                        ("clean_size__isnull", False),
                        models.Q(("output_key", ""), _negated=True),
                        models.Q(("kind", ""), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="documents_document_available_is_checked",
            ),
        ),
        migrations.AddConstraint(
            model_name="document",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "rejected"), models.Q(("refusal", ""), _negated=True)),
                    models.Q(models.Q(("status", "rejected"), _negated=True), ("refusal", "")),
                    _connector="OR",
                ),
                name="documents_document_refusal_recorded",
            ),
        ),
        migrations.AddIndex(
            model_name="downloadtoken",
            index=models.Index(fields=["expires_at"], name="documents_token_expiry_idx"),
        ),
        migrations.AddConstraint(
            model_name="downloadtoken",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("expires_at__gt", models.F("created_at")),
                    (
                        "expires_at__lte",
                        django.db.models.expressions.CombinedExpression(
                            models.F("created_at"), "+", models.Value(datetime.timedelta(seconds=60))
                        ),
                    ),
                ),
                name="documents_token_short_lived",
            ),
        ),
    ]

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
            name="PublicationSnapshot",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("source", models.CharField(max_length=64)),
                ("title", models.CharField(max_length=128)),
                ("coverage", models.TextField()),
                ("definition_version", models.CharField(max_length=32)),
                ("figures", models.JSONField()),
                (
                    "status",
                    models.CharField(
                        choices=[("draft", "Draft"), ("published", "Published"), ("discarded", "Discarded")],
                        default="draft",
                        max_length=16,
                    ),
                ),
                ("compared_up_to", models.PositiveIntegerField()),
                ("sequence", models.PositiveIntegerField(blank=True, null=True, unique=True)),
                ("prepared_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                (
                    "prepared_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="publications_prepared",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "published_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="publications_published",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="MembershipKey",
            fields=[
                ("id", models.PositiveSmallIntegerField(default=1, editable=False, primary_key=True, serialize=False)),
                ("sealed_key", models.TextField()),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(condition=models.Q(("id", 1)), name="publications_one_membership_key")
                ],
            },
        ),
        migrations.CreateModel(
            name="SnapshotCohort",
            fields=[
                (
                    "snapshot",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        primary_key=True,
                        related_name="cohort",
                        serialize=False,
                        to="publications.publicationsnapshot",
                    ),
                ),
                ("members", models.JSONField()),
            ],
        ),
        migrations.AddIndex(
            model_name="publicationsnapshot",
            index=models.Index(fields=["status", "prepared_at"], name="publications_status_idx"),
        ),
        migrations.AddIndex(
            model_name="publicationsnapshot",
            index=models.Index(fields=["source", "sequence"], name="publications_source_idx"),
        ),
        migrations.AddConstraint(
            model_name="publicationsnapshot",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("published_by__isnull", True),
                    models.Q(("published_by", models.F("prepared_by")), _negated=True),
                    _connector="OR",
                ),
                name="publications_snapshot_second_person",
            ),
        ),
        migrations.AddConstraint(
            model_name="publicationsnapshot",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("published_at__isnull", False),
                        ("published_by__isnull", False),
                        ("sequence__isnull", False),
                        ("status", "published"),
                    ),
                    models.Q(
                        ("published_by__isnull", True),
                        ("sequence__isnull", True),
                        ("status__in", ["draft", "discarded"]),
                    ),
                    _connector="OR",
                ),
                name="publications_snapshot_published_complete",
            ),
        ),
        migrations.AddConstraint(
            model_name="publicationsnapshot",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("sequence__isnull", True),
                    (
                        "sequence",
                        django.db.models.expressions.CombinedExpression(
                            models.F("compared_up_to"), "+", models.Value(1)
                        ),
                    ),
                    _connector="OR",
                ),
                name="publications_snapshot_compared_with_all",
            ),
        ),
    ]

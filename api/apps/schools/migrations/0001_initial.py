import uuid

import django.db.models.deletion
import django.db.models.functions.text
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("identity", "0005_actor_grant_check"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="School",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("archive_reason", models.CharField(blank=True, max_length=500)),
                ("code", models.CharField(max_length=32)),
                ("name", models.CharField(max_length=128)),
                ("county", models.CharField(blank=True, max_length=64)),
                (
                    "category",
                    models.CharField(
                        choices=[
                            ("National", "National"),
                            ("Extra-County", "Extra-County"),
                            ("County", "County"),
                            ("Sub-County", "Sub-County"),
                            ("College", "College"),
                        ],
                        max_length=16,
                    ),
                ),
                ("school_type", models.CharField(blank=True, max_length=64)),
                (
                    "archived_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "scope",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT, related_name="school", to="identity.scopenode"
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(("scope", models.F("id"))), name="schools_school_key_is_scope_key"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("version__gte", 1)), name="schools_school_version_positive"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("code", ""), _negated=True),
                            (
                                "code",
                                django.db.models.functions.text.Upper(django.db.models.functions.text.Trim("code")),
                            ),
                        ),
                        name="schools_school_code_normalized",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("name", ""), _negated=True),
                            ("name", django.db.models.functions.text.Trim("name")),
                        ),
                        name="schools_school_name_present_and_trimmed",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("category__in", ["National", "Extra-County", "County", "Sub-County", "College"])
                        ),
                        name="schools_school_known_category",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("archived_at__isnull", True), ("archive_reason", "")),
                            models.Q(("archived_at__isnull", False), models.Q(("archive_reason", ""), _negated=True)),
                            _connector="OR",
                        ),
                        name="schools_school_archive_consistent",
                    ),
                    models.UniqueConstraint(models.F("code"), name="schools_school_unique_code"),
                    models.UniqueConstraint(
                        django.db.models.functions.text.Lower("name"), name="schools_school_unique_name"
                    ),
                ],
            },
        ),
    ]

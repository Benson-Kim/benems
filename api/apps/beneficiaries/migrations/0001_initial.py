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
            name="BeneficiaryMergeRequest",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("source_version", models.PositiveIntegerField()),
                ("target_version", models.PositiveIntegerField()),
                ("reason", models.CharField(max_length=1000)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("approved", "Approved"),
                            ("rejected", "Rejected"),
                            ("lapsed", "Lapsed"),
                        ],
                        default="pending",
                        max_length=16,
                    ),
                ),
                ("decision_note", models.CharField(blank=True, max_length=1000)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("decided_at", models.DateTimeField(blank=True, null=True)),
                ("moved", models.JSONField(blank=True, default=dict)),
            ],
        ),
        migrations.CreateModel(
            name="BeneficiaryObservation",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("archive_reason", models.CharField(blank=True, max_length=500)),
                ("academic_record_id", models.UUIDField(blank=True, null=True)),
                (
                    "tone",
                    models.CharField(
                        choices=[
                            ("positive", "positive"),
                            ("needs-attention", "needs-attention"),
                            ("neutral", "neutral"),
                        ],
                        max_length=16,
                    ),
                ),
                ("title", models.CharField(max_length=150)),
                ("description", models.TextField(blank=True, max_length=4000)),
                ("category", models.CharField(blank=True, max_length=64)),
                ("subject", models.CharField(blank=True, max_length=64)),
                (
                    "audience",
                    models.CharField(
                        choices=[("teachers", "teachers"), ("staff", "staff"), ("guardian", "guardian")],
                        default="staff",
                        max_length=16,
                    ),
                ),
                ("observed_on", models.DateField()),
            ],
        ),
        migrations.CreateModel(
            name="BeneficiaryStatusHistory",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "from_status",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("Active", "Active"),
                            ("On Hold", "On Hold"),
                            ("Needs Follow-up", "Needs Follow-up"),
                            ("Graduated Secondary", "Graduated Secondary"),
                            ("Awaiting Placement", "Awaiting Placement"),
                            ("Transferred", "Transferred"),
                            ("Inactive", "Inactive"),
                        ],
                        max_length=32,
                    ),
                ),
                (
                    "to_status",
                    models.CharField(
                        choices=[
                            ("Active", "Active"),
                            ("On Hold", "On Hold"),
                            ("Needs Follow-up", "Needs Follow-up"),
                            ("Graduated Secondary", "Graduated Secondary"),
                            ("Awaiting Placement", "Awaiting Placement"),
                            ("Transferred", "Transferred"),
                            ("Inactive", "Inactive"),
                        ],
                        max_length=32,
                    ),
                ),
                ("effective_on", models.DateField()),
                ("note", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
            ],
        ),
        migrations.CreateModel(
            name="FamilyMember",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("archive_reason", models.CharField(blank=True, max_length=500)),
                ("full_name", models.CharField(max_length=150)),
                ("relationship", models.CharField(max_length=64)),
                ("is_guardian", models.BooleanField(default=False)),
                ("is_primary_contact", models.BooleanField(default=False)),
                ("phone", models.CharField(blank=True, max_length=32)),
                ("email", models.CharField(blank=True, max_length=254)),
                ("occupation", models.CharField(blank=True, max_length=128)),
                ("date_of_birth", models.DateField(blank=True, null=True)),
                ("gender", models.CharField(blank=True, max_length=32)),
                ("marital_status", models.CharField(blank=True, max_length=32)),
                ("employment_status", models.CharField(blank=True, max_length=64)),
                ("education_level", models.CharField(blank=True, max_length=64)),
                ("monthly_income", models.CharField(blank=True, max_length=64)),
                ("id_number", models.CharField(blank=True, max_length=32)),
                ("notes", models.TextField(blank=True, max_length=4000)),
            ],
        ),
        migrations.CreateModel(
            name="FamilyNote",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("archive_reason", models.CharField(blank=True, max_length=500)),
                ("category", models.CharField(blank=True, max_length=64)),
                ("body", models.TextField(max_length=4000)),
                (
                    "audience",
                    models.CharField(
                        choices=[("school_staff", "school_staff"), ("all_staff", "all_staff"), ("private", "private")],
                        default="all_staff",
                        max_length=16,
                    ),
                ),
                ("noted_on", models.DateField()),
            ],
        ),
        migrations.CreateModel(
            name="Beneficiary",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("archive_reason", models.CharField(blank=True, max_length=500)),
                ("kh_code", models.CharField(max_length=32)),
                ("full_name", models.CharField(max_length=150)),
                (
                    "stage",
                    models.CharField(
                        choices=[
                            ("Secondary student", "Secondary student"),
                            ("College student", "College student"),
                            ("Graduate", "Graduate"),
                        ],
                        max_length=32,
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("Active", "Active"),
                            ("On Hold", "On Hold"),
                            ("Needs Follow-up", "Needs Follow-up"),
                            ("Graduated Secondary", "Graduated Secondary"),
                            ("Awaiting Placement", "Awaiting Placement"),
                            ("Transferred", "Transferred"),
                            ("Inactive", "Inactive"),
                        ],
                        default="Active",
                        max_length=32,
                    ),
                ),
                ("level", models.CharField(blank=True, max_length=32)),
                ("county", models.CharField(blank=True, max_length=64)),
                ("case_owner", models.CharField(blank=True, max_length=150)),
                ("last_contact_on", models.DateField(blank=True, null=True)),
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
                    "merged_into",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="merged_sources",
                        to="beneficiaries.beneficiary",
                    ),
                ),
            ],
        ),
    ]

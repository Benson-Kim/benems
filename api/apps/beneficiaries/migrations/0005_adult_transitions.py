import uuid

import django.db.models.deletion
import django.db.models.functions.datetime
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("beneficiaries", "0004_owner_read"),
        ("identity", "0018_grant_delegation_guard"),
        ("schools", "0002_row_access"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AdultDataConsentRecord",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "purpose_code",
                    models.CharField(
                        choices=[
                            ("programme_records", "programme_records"),
                            ("programme_contact", "programme_contact"),
                            ("public_stories", "public_stories"),
                        ],
                        max_length=32,
                    ),
                ),
                ("policy_version_code", models.CharField(max_length=32)),
                (
                    "consent_action",
                    models.CharField(
                        choices=[("granted", "granted"), ("declined", "declined"), ("withdrawn", "withdrawn")],
                        max_length=16,
                    ),
                ),
                ("sealed_note", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
            ],
        ),
        migrations.CreateModel(
            name="MajorityTransitionCase",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending_verification", "pending_verification"),
                            ("verified_eligible", "verified_eligible"),
                            ("portal_invited", "portal_invited"),
                            ("adult_consent_pending", "adult_consent_pending"),
                            ("completed", "completed"),
                        ],
                        default="pending_verification",
                        max_length=32,
                    ),
                ),
                ("verified_at", models.DateTimeField(blank=True, null=True)),
                ("verification_note", models.TextField(blank=True, max_length=4000)),
                ("evidence_document_ref", models.CharField(blank=True, max_length=200)),
                ("decision_note", models.TextField(blank=True, max_length=4000)),
                ("completed_at", models.DateTimeField(blank=True, null=True)),
                ("guardian_grants_sunset", models.PositiveSmallIntegerField(default=0)),
            ],
        ),
        migrations.AddField(
            model_name="beneficiary",
            name="adult_consent_recorded_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="beneficiary",
            name="attained_majority_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="beneficiary",
            name="birth_year",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="beneficiary",
            name="date_of_birth",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="beneficiary",
            name="dob_verified_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="beneficiary",
            name="dob_verified_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="beneficiary",
            name="guardian_consent_member",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="beneficiaries.familymember",
            ),
        ),
        migrations.AddField(
            model_name="beneficiary",
            name="guardian_consent_status",
            field=models.CharField(
                choices=[
                    ("not_applicable", "not_applicable"),
                    ("pending", "pending"),
                    ("verified", "verified"),
                    ("withdrawn", "withdrawn"),
                    ("expired", "expired"),
                ],
                default="pending",
                max_length=16,
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiary",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("birth_year__isnull", True),
                    models.Q(("birth_year__gte", 1950), ("birth_year__lte", 2100)),
                    _connector="OR",
                ),
                name="beneficiaries_birth_year_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiary",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("date_of_birth__isnull", True),
                    models.Q(
                        ("birth_year__isnull", False),
                        ("birth_year", django.db.models.functions.datetime.ExtractYear("date_of_birth")),
                    ),
                    _connector="OR",
                ),
                name="beneficiaries_birth_details_agree",
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiary",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("dob_verified_at__isnull", True), ("dob_verified_by__isnull", True)),
                    models.Q(
                        ("dob_verified_at__isnull", False),
                        ("dob_verified_by__isnull", False),
                        models.Q(("date_of_birth__isnull", False), ("birth_year__isnull", False), _connector="OR"),
                    ),
                    _connector="OR",
                ),
                name="beneficiaries_dob_verified_by_someone",
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiary",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("attained_majority_at__isnull", True), ("dob_verified_at__isnull", False), _connector="OR"
                ),
                name="beneficiaries_majority_is_verified",
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiary",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("guardian_consent_status__in", ["not_applicable", "pending", "verified", "withdrawn", "expired"])
                ),
                name="beneficiaries_known_guardian_consent",
            ),
        ),
        migrations.AddField(
            model_name="adultdataconsentrecord",
            name="beneficiary",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="adult_consents",
                to="beneficiaries.beneficiary",
            ),
        ),
        migrations.AddField(
            model_name="adultdataconsentrecord",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
            ),
        ),
        migrations.AddField(
            model_name="majoritytransitioncase",
            name="adult_user",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="majoritytransitioncase",
            name="beneficiary",
            field=models.OneToOneField(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="majority_case",
                to="beneficiaries.beneficiary",
            ),
        ),
        migrations.AddField(
            model_name="majoritytransitioncase",
            name="invitation",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="identity.invitation",
            ),
        ),
        migrations.AddField(
            model_name="majoritytransitioncase",
            name="verified_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddIndex(
            model_name="adultdataconsentrecord",
            index=models.Index(fields=["beneficiary", "-created_at"], name="beneficiaries_consent_recent"),
        ),
        migrations.AddConstraint(
            model_name="adultdataconsentrecord",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("purpose_code__in", ["programme_records", "programme_contact", "public_stories"]),
                    ("consent_action__in", ["granted", "declined", "withdrawn"]),
                    models.Q(("policy_version_code", ""), _negated=True),
                ),
                name="beneficiaries_consent_known_values",
            ),
        ),
        migrations.AddIndex(
            model_name="majoritytransitioncase",
            index=models.Index(fields=["status", "-created_at"], name="beneficiaries_majority_queue"),
        ),
        migrations.AddConstraint(
            model_name="majoritytransitioncase",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "status__in",
                        [
                            "pending_verification",
                            "verified_eligible",
                            "portal_invited",
                            "adult_consent_pending",
                            "completed",
                        ],
                    )
                ),
                name="beneficiaries_majority_known_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="majoritytransitioncase",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("status", "pending_verification"), ("verified_at__isnull", True), ("verified_by__isnull", True)
                    ),
                    models.Q(
                        models.Q(("status", "pending_verification"), _negated=True),
                        ("verified_at__isnull", False),
                        ("verified_by__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="beneficiaries_majority_verified_by_someone",
            ),
        ),
        migrations.AddConstraint(
            model_name="majoritytransitioncase",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "portal_invited"), _negated=True),
                    ("invitation__isnull", False),
                    _connector="OR",
                ),
                name="beneficiaries_majority_invited",
            ),
        ),
        migrations.AddConstraint(
            model_name="majoritytransitioncase",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status__in", ["adult_consent_pending", "completed"]), _negated=True),
                    ("adult_user__isnull", False),
                    _connector="OR",
                ),
                name="beneficiaries_majority_has_account",
            ),
        ),
        migrations.AddConstraint(
            model_name="majoritytransitioncase",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "completed"), ("completed_at__isnull", False)),
                    models.Q(models.Q(("status", "completed"), _negated=True), ("completed_at__isnull", True)),
                    _connector="OR",
                ),
                name="beneficiaries_majority_completed_once",
            ),
        ),
    ]

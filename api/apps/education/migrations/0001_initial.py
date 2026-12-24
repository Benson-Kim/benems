import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("beneficiaries", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="SurveySubmission",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("instrument_id", models.CharField(max_length=32)),
                ("instrument_version", models.PositiveSmallIntegerField()),
                (
                    "status",
                    models.CharField(
                        choices=[("assigned", "Assigned"), ("submitted", "Submitted")],
                        default="assigned",
                        max_length=16,
                    ),
                ),
                ("assigned_on", models.DateField()),
                ("due_on", models.DateField(blank=True, null=True)),
                ("answers", models.JSONField(blank=True, default=dict)),
                ("submitted_at", models.DateTimeField(blank=True, null=True)),
                (
                    "assigned_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "beneficiary",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="surveys",
                        to="beneficiaries.beneficiary",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="SurveyStaffNote",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("body", models.TextField(max_length=4000)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "author",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "survey",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="staff_notes",
                        to="education.surveysubmission",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="TranscriptSubmission",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("institution", models.CharField(max_length=120)),
                ("year", models.PositiveSmallIntegerField()),
                (
                    "period",
                    models.CharField(
                        choices=[
                            ("Term 1", "Term 1"),
                            ("Term 2", "Term 2"),
                            ("Term 3", "Term 3"),
                            ("Semester 1", "Semester 1"),
                            ("Semester 2", "Semester 2"),
                            ("Full year", "Full year"),
                        ],
                        max_length=16,
                    ),
                ),
                ("file_name", models.CharField(max_length=160)),
                ("file_size", models.PositiveIntegerField()),
                ("file_type", models.CharField(max_length=32)),
                ("document_id", models.UUIDField(blank=True, null=True)),
                ("uploaded_on", models.DateField()),
                (
                    "status",
                    models.CharField(
                        choices=[("received", "Received"), ("verified", "Verified"), ("returned", "Returned")],
                        default="received",
                        max_length=16,
                    ),
                ),
                ("return_reason", models.CharField(blank=True, max_length=500)),
                (
                    "beneficiary",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="transcripts",
                        to="beneficiaries.beneficiary",
                    ),
                ),
                (
                    "reviewed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="TranscriptStaffNote",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("body", models.TextField(max_length=4000)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "author",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "transcript",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="staff_notes",
                        to="education.transcriptsubmission",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="AcademicRecord",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("revision", models.PositiveIntegerField(default=1)),
                ("academic_year", models.CharField(max_length=16)),
                ("term", models.CharField(max_length=32)),
                ("level", models.CharField(max_length=32)),
                ("recorded_on", models.DateField()),
                ("subjects_recorded", models.PositiveSmallIntegerField(default=0)),
                ("average_grade", models.CharField(blank=True, max_length=16)),
                ("grade_label", models.CharField(blank=True, max_length=32)),
                ("grade_points", models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True)),
                ("position", models.PositiveIntegerField(blank=True, null=True)),
                ("total_in_class", models.PositiveIntegerField(blank=True, null=True)),
                ("notes", models.TextField(blank=True)),
                ("is_withdrawn", models.BooleanField(default=False)),
                ("change_reason", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "beneficiary",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="academic_records",
                        to="beneficiaries.beneficiary",
                    ),
                ),
                (
                    "recorded_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "supersedes",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="superseded_by",
                        to="education.academicrecord",
                    ),
                ),
            ],
            options={
                "indexes": [models.Index(fields=["beneficiary", "-created_at"], name="education_record_recent")],
                "constraints": [
                    models.UniqueConstraint(
                        condition=models.Q(("supersedes__isnull", True)),
                        fields=("beneficiary", "academic_year", "term"),
                        name="education_record_one_start_per_term",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("is_withdrawn", False), ("revision", 1), ("supersedes__isnull", True)),
                            models.Q(
                                ("revision__gt", 1),
                                ("supersedes__isnull", False),
                                models.Q(("change_reason", ""), _negated=True),
                            ),
                            _connector="OR",
                        ),
                        name="education_record_revision_explained",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("supersedes", models.F("id")), _negated=True),
                        name="education_record_not_its_own_successor",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("academic_year__regex", "^[0-9]{4}(/[0-9]{4})?$"),
                            ("term__in", ["Term 1", "Term 2", "Term 3", "Semester 1", "Semester 2", "Full year"]),
                            models.Q(("level", ""), _negated=True),
                        ),
                        name="education_record_term_named",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("position__isnull", True),
                            ("total_in_class__isnull", True),
                            models.Q(("position__gte", 1), ("position__lte", models.F("total_in_class"))),
                            _connector="OR",
                        ),
                        name="education_record_position_in_class",
                    ),
                    models.UniqueConstraint(
                        fields=("id", "beneficiary", "academic_year", "term"), name="education_record_term_identity"
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="GraduateProfile",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("kcse_year", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("enrolments", models.JSONField(blank=True, default=list)),
                ("follow_up_reason", models.CharField(blank=True, max_length=500)),
                (
                    "beneficiary",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="graduate_profile",
                        to="beneficiaries.beneficiary",
                    ),
                ),
                (
                    "follow_up_owner",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            ("kcse_year__isnull", True), ("kcse_year__range", (1980, 2100)), _connector="OR"
                        ),
                        name="education_graduate_kcse_year",
                    )
                ],
            },
        ),
        migrations.AddIndex(
            model_name="surveysubmission",
            index=models.Index(fields=["beneficiary", "-created_at"], name="education_survey_recent"),
        ),
        migrations.AddIndex(
            model_name="surveysubmission",
            index=models.Index(fields=["created_at", "id"], name="education_survey_queue"),
        ),
        migrations.AddConstraint(
            model_name="surveysubmission",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "assigned"), ("submitted_at__isnull", True)),
                    models.Q(("status", "submitted"), ("submitted_at__isnull", False)),
                    _connector="OR",
                ),
                name="education_survey_submission_dated",
            ),
        ),
        migrations.AddConstraint(
            model_name="surveysubmission",
            constraint=models.CheckConstraint(
                condition=models.Q(("due_on__isnull", True), ("due_on__gte", models.F("assigned_on")), _connector="OR"),
                name="education_survey_due_after",
            ),
        ),
        migrations.AddIndex(
            model_name="surveystaffnote",
            index=models.Index(fields=["survey", "-created_at"], name="education_survey_note_recent"),
        ),
        migrations.AddConstraint(
            model_name="surveystaffnote",
            constraint=models.CheckConstraint(
                condition=models.Q(("body", ""), _negated=True), name="education_survey_note_has_text"
            ),
        ),
        migrations.AddIndex(
            model_name="transcriptsubmission",
            index=models.Index(fields=["beneficiary", "-created_at"], name="education_transcript_recent"),
        ),
        migrations.AddIndex(
            model_name="transcriptsubmission",
            index=models.Index(fields=["created_at", "id"], name="education_transcript_queue"),
        ),
        migrations.AddConstraint(
            model_name="transcriptsubmission",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "returned"), models.Q(("return_reason", ""), _negated=True)),
                    models.Q(("status__in", ["received", "verified"]), ("return_reason", "")),
                    _connector="OR",
                ),
                name="education_transcript_return_explained",
            ),
        ),
        migrations.AddConstraint(
            model_name="transcriptsubmission",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("reviewed_by__isnull", True), ("status", "received")),
                    models.Q(models.Q(("status", "received"), _negated=True), ("reviewed_by__isnull", False)),
                    _connector="OR",
                ),
                name="education_transcript_review_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="transcriptsubmission",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("period__in", ["Term 1", "Term 2", "Term 3", "Semester 1", "Semester 2", "Full year"])
                ),
                name="education_transcript_known_period",
            ),
        ),
        migrations.AddConstraint(
            model_name="transcriptsubmission",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "returned"), _negated=True),
                fields=("beneficiary", "year", "period"),
                name="education_transcript_one_per_period",
            ),
        ),
        migrations.AddIndex(
            model_name="transcriptstaffnote",
            index=models.Index(fields=["transcript", "-created_at"], name="education_transcript_note_new"),
        ),
        migrations.AddConstraint(
            model_name="transcriptstaffnote",
            constraint=models.CheckConstraint(
                condition=models.Q(("body", ""), _negated=True), name="education_transcript_note_has_text"
            ),
        ),
    ]

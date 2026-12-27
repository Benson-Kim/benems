import uuid

import django.db.models.deletion
import django.db.models.functions.text
import django.db.models.lookups
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models

import apps.scholarships.models.rubrics


class Migration(migrations.Migration):
    dependencies = [
        ("beneficiaries", "0006_adult_transition_rules"),
        ("scholarships", "0002_scholarships_rls_and_worm"),
        ("surveys", "0003_first_instruments"),
        ("workspaces", "0002_committee_rules"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="scholarshipcycle",
            name="opened_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="scholarshipcycle",
            name="opened_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="scholarshipcycle",
            name="owner_committee",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.RESTRICT,
                related_name="+",
                to="workspaces.committeeworkspace",
            ),
        ),
        migrations.AddField(
            model_name="scholarshipcycle",
            name="score_visibility_policy",
            field=models.CharField(
                choices=[
                    ("blind_until_recommendation_submitted", "Blind until recommendation submitted"),
                    ("coordinator_triage_only", "Coordinator triage only"),
                    ("visible_to_assigned_reviewers", "Visible to assigned reviewers"),
                ],
                db_default="blind_until_recommendation_submitted",
                default="blind_until_recommendation_submitted",
                max_length=40,
            ),
        ),
        migrations.CreateModel(
            name="ApplicationFactSnapshot",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("revision", models.PositiveIntegerField()),
                ("sealed_inputs_token", models.TextField()),
                ("inputs_commitment_sha256", models.CharField(max_length=64)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "application",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="fact_snapshots",
                        to="scholarships.scholarshipapplication",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="BeneficiaryFactAttestation",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("fact_key", models.CharField(max_length=64)),
                ("coded_value_json", models.JSONField(blank=True, null=True)),
                ("sealed_value", models.TextField()),
                ("source_answers_sha256", models.CharField(blank=True, max_length=64)),
                ("effective_on", models.DateField()),
                ("attested_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("sealed_evidence_note", models.TextField(blank=True)),
                ("sealed_source_ref", models.TextField(blank=True)),
                ("sealed_answers_nonce", models.TextField(blank=True)),
                (
                    "attested_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "beneficiary",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="scholarship_attestations",
                        to="beneficiaries.beneficiary",
                    ),
                ),
                (
                    "source_survey_submission",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="surveys.surveysubmission",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="EligibilityEvaluation",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("revision", models.PositiveIntegerField()),
                ("evaluation_sequence", models.PositiveIntegerField()),
                (
                    "gate_outcome",
                    models.CharField(
                        choices=[
                            ("ELIGIBLE", "Eligible"),
                            ("INELIGIBLE", "Ineligible"),
                            ("NEEDS_VERIFICATION", "Needs verification"),
                        ],
                        max_length=24,
                    ),
                ),
                ("total_score_bps", models.PositiveIntegerField()),
                ("verified_parameter_count", models.PositiveSmallIntegerField()),
                ("sealed_details", models.TextField()),
                ("submitted_at", models.DateTimeField()),
                ("evaluated_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "application",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="evaluations",
                        to="scholarships.scholarshipapplication",
                    ),
                ),
                (
                    "fact_snapshot",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="evaluation",
                        to="scholarships.applicationfactsnapshot",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="EligibilityContestRequest",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("sealed_reasons", models.TextField()),
                ("sealed_applicant_statement", models.TextField()),
                ("sealed_resolution_note", models.TextField(blank=True)),
                (
                    "state",
                    models.CharField(
                        choices=[("open", "Open"), ("upheld", "Upheld"), ("reassessed", "Reassessed")],
                        default="open",
                        max_length=16,
                    ),
                ),
                ("submitted_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("due_on", models.DateField()),
                ("adjudicated_at", models.DateTimeField(blank=True, null=True)),
                ("version", models.PositiveIntegerField(default=1)),
                (
                    "adjudicated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "application",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="contests",
                        to="scholarships.scholarshipapplication",
                    ),
                ),
                (
                    "submitted_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "evaluation",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="contest",
                        to="scholarships.eligibilityevaluation",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="RubricAmendmentRequest",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "state",
                    models.CharField(
                        choices=[("proposed", "Proposed"), ("approved", "Approved")], default="proposed", max_length=16
                    ),
                ),
                ("board_justification", models.TextField(max_length=2000)),
                ("dpia_reference_code", models.CharField(max_length=64)),
                ("proposed_gates_ast_json", models.JSONField()),
                ("proposed_parameters_json", models.JSONField()),
                ("impact_summary_json", models.JSONField(default=dict)),
                ("proposed_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("version", models.PositiveIntegerField(default=1)),
                (
                    "approved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "cycle",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="rubric_amendments",
                        to="scholarships.scholarshipcycle",
                    ),
                ),
                (
                    "proposed_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="RubricVersion",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version_number", models.PositiveIntegerField()),
                (
                    "status",
                    models.CharField(
                        choices=[("draft", "Draft"), ("frozen", "Frozen"), ("superseded", "Superseded")],
                        default="draft",
                        max_length=16,
                    ),
                ),
                ("gates_ast_json", models.JSONField()),
                ("parameters_json", models.JSONField()),
                ("tie_breakers_json", models.JSONField(default=apps.scholarships.models.rubrics._tie_breakers)),
                ("contributor_user_ids", models.JSONField(default=list)),
                ("rules_sha256", models.CharField(max_length=64)),
                ("dpia_reference_code", models.CharField(blank=True, max_length=64)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("frozen_at", models.DateTimeField(blank=True, null=True)),
                (
                    "amendment",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="resulting_version",
                        to="scholarships.rubricamendmentrequest",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "cycle",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="rubrics",
                        to="scholarships.scholarshipcycle",
                    ),
                ),
                (
                    "frozen_by",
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
        migrations.AddField(
            model_name="rubricamendmentrequest",
            name="base_version",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="+", to="scholarships.rubricversion"
            ),
        ),
        migrations.AddField(
            model_name="eligibilityevaluation",
            name="rubric_version",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="evaluations", to="scholarships.rubricversion"
            ),
        ),
        migrations.AddField(
            model_name="applicationfactsnapshot",
            name="rubric_version",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="+", to="scholarships.rubricversion"
            ),
        ),
        migrations.AddField(
            model_name="scholarshipcycle",
            name="active_rubric_version",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.RESTRICT,
                related_name="+",
                to="scholarships.rubricversion",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipcycle",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "score_visibility_policy__in",
                        [
                            "blind_until_recommendation_submitted",
                            "coordinator_triage_only",
                            "visible_to_assigned_reviewers",
                        ],
                    )
                ),
                name="scholarships_cycle_known_visibility",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipcycle",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("active_rubric_version__isnull", True),
                        ("opened_at__isnull", True),
                        ("opened_by__isnull", True),
                    ),
                    models.Q(
                        ("active_rubric_version__isnull", False),
                        ("opened_at__isnull", False),
                        ("opened_by__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="scholarships_cycle_opened_with_rules",
            ),
        ),
        migrations.AddIndex(
            model_name="beneficiaryfactattestation",
            index=models.Index(
                fields=["beneficiary", "fact_key", "-effective_on", "-attested_at"], name="scholarships_attest_latest"
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiaryfactattestation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("sealed_answers_nonce", ""),
                        ("source_answers_sha256", ""),
                        ("source_survey_submission__isnull", True),
                    ),
                    models.Q(
                        ("source_answers_sha256__regex", "^[0-9a-f]{64}$"),
                        ("source_survey_submission__isnull", False),
                        models.Q(
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Trim("sealed_answers_nonce"), models.Value("")
                            ),
                            _negated=True,
                        ),
                    ),
                    _connector="OR",
                ),
                name="scholarships_attestation_source_pinned",
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiaryfactattestation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("sealed_value", ""), ("sealed_value__startswith", "gAAAA"), _connector="OR"),
                    models.Q(
                        ("sealed_evidence_note", ""), ("sealed_evidence_note__startswith", "gAAAA"), _connector="OR"
                    ),
                    models.Q(("sealed_source_ref", ""), ("sealed_source_ref__startswith", "gAAAA"), _connector="OR"),
                    models.Q(
                        ("sealed_answers_nonce", ""), ("sealed_answers_nonce__startswith", "gAAAA"), _connector="OR"
                    ),
                    models.Q(
                        django.db.models.lookups.Exact(
                            django.db.models.functions.text.Trim("sealed_value"), models.Value("")
                        ),
                        _negated=True,
                    ),
                ),
                name="scholarships_attestation_text_sealed",
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiaryfactattestation",
            constraint=models.CheckConstraint(
                condition=models.Q(("coded_value_json__isnull", True)), name="scholarships_attestation_value_dropped"
            ),
        ),
        migrations.AddIndex(
            model_name="eligibilitycontestrequest",
            index=models.Index(fields=["state", "due_on"], name="scholarships_contest_due"),
        ),
        migrations.AddConstraint(
            model_name="eligibilitycontestrequest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("sealed_reasons", ""), ("sealed_reasons__startswith", "gAAAA"), _connector="OR"),
                    models.Q(
                        ("sealed_applicant_statement", ""),
                        ("sealed_applicant_statement__startswith", "gAAAA"),
                        _connector="OR",
                    ),
                    models.Q(
                        ("sealed_resolution_note", ""), ("sealed_resolution_note__startswith", "gAAAA"), _connector="OR"
                    ),
                    models.Q(
                        django.db.models.lookups.Exact(
                            django.db.models.functions.text.Trim("sealed_reasons"), models.Value("")
                        ),
                        _negated=True,
                    ),
                    models.Q(
                        django.db.models.lookups.Exact(
                            django.db.models.functions.text.Trim("sealed_applicant_statement"), models.Value("")
                        ),
                        _negated=True,
                    ),
                ),
                name="scholarships_contest_text_sealed",
            ),
        ),
        migrations.AddConstraint(
            model_name="eligibilitycontestrequest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("adjudicated_at__isnull", True),
                        ("adjudicated_by__isnull", True),
                        ("sealed_resolution_note", ""),
                        ("state", "open"),
                    ),
                    models.Q(
                        ("state__in", ["reassessed", "upheld"]),
                        ("adjudicated_at__isnull", False),
                        ("adjudicated_by__isnull", False),
                        models.Q(
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Trim("sealed_resolution_note"), models.Value("")
                            ),
                            _negated=True,
                        ),
                    ),
                    _connector="OR",
                ),
                name="scholarships_contest_answered_by_someone",
            ),
        ),
        migrations.AddConstraint(
            model_name="rubricversion",
            constraint=models.UniqueConstraint(
                fields=("cycle", "version_number"), name="scholarships_rubric_one_per_number"
            ),
        ),
        migrations.AddConstraint(
            model_name="rubricversion",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "draft")), fields=("cycle",), name="scholarships_rubric_one_draft"
            ),
        ),
        migrations.AddConstraint(
            model_name="rubricversion",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "frozen")), fields=("cycle",), name="scholarships_rubric_one_in_force"
            ),
        ),
        migrations.AddConstraint(
            model_name="rubricversion",
            constraint=models.CheckConstraint(
                condition=models.Q(("version__gte", 1), ("version_number__gte", 1)), name="scholarships_rubric_counted"
            ),
        ),
        migrations.AddConstraint(
            model_name="rubricversion",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["draft", "frozen", "superseded"])),
                name="scholarships_rubric_known_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="rubricversion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("frozen_at__isnull", True), ("frozen_by__isnull", True), ("status", "draft")),
                    models.Q(
                        ("frozen_at__isnull", False),
                        ("frozen_by__isnull", False),
                        models.Q(("status", "draft"), _negated=True),
                        models.Q(
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Trim("dpia_reference_code"), models.Value("")
                            ),
                            _negated=True,
                        ),
                    ),
                    _connector="OR",
                ),
                name="scholarships_rubric_frozen_by_someone",
            ),
        ),
        migrations.AddConstraint(
            model_name="rubricversion",
            constraint=models.CheckConstraint(
                condition=models.Q(("rules_sha256__regex", "^[0-9a-f]{64}$")), name="scholarships_rubric_digest"
            ),
        ),
        migrations.AddIndex(
            model_name="rubricamendmentrequest",
            index=models.Index(fields=["cycle", "-proposed_at"], name="scholarships_amend_recent"),
        ),
        migrations.AddConstraint(
            model_name="rubricamendmentrequest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        django.db.models.lookups.Exact(
                            django.db.models.functions.text.Trim("board_justification"), models.Value("")
                        ),
                        _negated=True,
                    ),
                    models.Q(
                        django.db.models.lookups.Exact(
                            django.db.models.functions.text.Trim("dpia_reference_code"), models.Value("")
                        ),
                        _negated=True,
                    ),
                ),
                name="scholarships_amendment_explained",
            ),
        ),
        migrations.AddConstraint(
            model_name="rubricamendmentrequest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("approved_at__isnull", True), ("approved_by__isnull", True), ("state", "proposed")),
                    models.Q(("approved_at__isnull", False), ("approved_by__isnull", False), ("state", "approved")),
                    _connector="OR",
                ),
                name="scholarships_amendment_approved_by_someone",
            ),
        ),
        migrations.AddConstraint(
            model_name="rubricamendmentrequest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("approved_by__isnull", True),
                    models.Q(("approved_by", models.F("proposed_by")), _negated=True),
                    _connector="OR",
                ),
                name="scholarships_amendment_two_people",
            ),
        ),
        migrations.AddIndex(
            model_name="eligibilityevaluation",
            index=models.Index(fields=["rubric_version", "application"], name="scholarships_eval_by_rubric"),
        ),
        migrations.AddConstraint(
            model_name="eligibilityevaluation",
            constraint=models.UniqueConstraint(
                fields=("application", "evaluation_sequence"), name="scholarships_evaluation_in_sequence"
            ),
        ),
        migrations.AddConstraint(
            model_name="eligibilityevaluation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("evaluation_sequence__gte", 1),
                    ("total_score_bps__lte", 10000),
                    ("gate_outcome__in", ["ELIGIBLE", "INELIGIBLE", "NEEDS_VERIFICATION"]),
                ),
                name="scholarships_evaluation_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="eligibilityevaluation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("sealed_details", ""), ("sealed_details__startswith", "gAAAA"), _connector="OR"),
                    models.Q(
                        django.db.models.lookups.Exact(
                            django.db.models.functions.text.Trim("sealed_details"), models.Value("")
                        ),
                        _negated=True,
                    ),
                ),
                name="scholarships_evaluation_text_sealed",
            ),
        ),
        migrations.AddConstraint(
            model_name="applicationfactsnapshot",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("sealed_inputs_token", ""), ("sealed_inputs_token__startswith", "gAAAA"), _connector="OR"
                    ),
                    models.Q(
                        django.db.models.lookups.Exact(
                            django.db.models.functions.text.Trim("sealed_inputs_token"), models.Value("")
                        ),
                        _negated=True,
                    ),
                ),
                name="scholarships_snapshot_sealed",
            ),
        ),
        migrations.AddConstraint(
            model_name="applicationfactsnapshot",
            constraint=models.CheckConstraint(
                condition=models.Q(("inputs_commitment_sha256__regex", "^[0-9a-f]{64}$")),
                name="scholarships_snapshot_digest",
            ),
        ),
    ]

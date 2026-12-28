from __future__ import annotations

import uuid
from datetime import datetime

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.identity.models import AppUser
from apps.platform.db.model_checks import choices, filled, one_of, sealed
from apps.scholarships.domain.enums import ContestState
from apps.scholarships.domain.rubric import FULL_BPS, GateOutcome
from apps.scholarships.models.applications import ScholarshipApplication
from apps.scholarships.models.rubrics import SHA256, RubricVersion


class BeneficiaryFactAttestation(models.Model):
    """A fact no record holds, vouched for by a member of staff with no tie to the person. Append-only: a later one
    counts in place of an earlier one."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    beneficiary = models.ForeignKey(
        "beneficiaries.Beneficiary", on_delete=models.PROTECT, related_name="scholarship_attestations"
    )
    fact_key = models.CharField(max_length=64)
    # As it was given, so the database can hold it against the list and the survey. The database then drops it, and
    # the row keeps only the sealed value.
    coded_value_json = models.JSONField(null=True, blank=True)
    sealed_value = models.TextField()
    # The answers it rests on, with their digest, so it can be told later exactly what was read. The digest covers a
    # secret number sealed with the rest, so that nobody can match it to guessed answers once the person is erased.
    source_survey_submission = models.ForeignKey(
        "surveys.SurveySubmission", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    source_answers_sha256 = models.CharField(max_length=64, blank=True)
    effective_on = models.DateField()
    attested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    attested_at = models.DateTimeField(default=timezone.now, editable=False)
    # All sealed under the person's own key.
    sealed_evidence_note = models.TextField(blank=True)
    sealed_source_ref = models.TextField(blank=True)
    sealed_answers_nonce = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(source_survey_submission__isnull=True, source_answers_sha256="", sealed_answers_nonce="")
                | Q(
                    source_survey_submission__isnull=False,
                    source_answers_sha256__regex=SHA256,
                )
                & filled("sealed_answers_nonce"),
                name="scholarships_attestation_source_pinned",
            ),
            models.CheckConstraint(
                condition=sealed("sealed_value", "sealed_evidence_note", "sealed_source_ref", "sealed_answers_nonce")
                & filled("sealed_value"),
                name="scholarships_attestation_text_sealed",
            ),
            models.CheckConstraint(
                condition=Q(coded_value_json__isnull=True), name="scholarships_attestation_value_dropped"
            ),
        ]
        indexes = [
            models.Index(
                fields=["beneficiary", "fact_key", "-effective_on", "-attested_at"], name="scholarships_attest_latest"
            )
        ]

    def __str__(self) -> str:
        return f"Attestation {self.id}"


class ApplicationFactSnapshot(models.Model):
    """The facts one evaluation was made from. Nothing readable is stored: the facts are sealed under the graduate's
    key, and the digest covers a secret number kept with them, so it cannot be matched to guessed facts."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.ForeignKey(ScholarshipApplication, on_delete=models.PROTECT, related_name="fact_snapshots")
    revision = models.PositiveIntegerField()
    rubric_version = models.ForeignKey(RubricVersion, on_delete=models.PROTECT, related_name="+")
    sealed_inputs_token = models.TextField()
    inputs_commitment_sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=sealed("sealed_inputs_token") & filled("sealed_inputs_token"),
                name="scholarships_snapshot_sealed",
            ),
            models.CheckConstraint(
                condition=Q(inputs_commitment_sha256__regex=SHA256), name="scholarships_snapshot_digest"
            ),
        ]

    def __str__(self) -> str:
        return f"Fact snapshot {self.id}"


class EligibilityEvaluation(models.Model):
    """What the rules made of an application at one moment. A new evaluation is a new row, and the latest one counts."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.ForeignKey(ScholarshipApplication, on_delete=models.PROTECT, related_name="evaluations")
    revision = models.PositiveIntegerField()
    rubric_version = models.ForeignKey(RubricVersion, on_delete=models.PROTECT, related_name="evaluations")
    fact_snapshot = models.OneToOneField(ApplicationFactSnapshot, on_delete=models.PROTECT, related_name="evaluation")
    evaluation_sequence = models.PositiveIntegerField()
    gate_outcome = models.CharField(max_length=24, choices=choices(GateOutcome))
    total_score_bps = models.PositiveIntegerField()
    verified_parameter_count = models.PositiveSmallIntegerField()
    # The points for each criterion and the reasons for the outcome, sealed under the graduate's key. The total and the
    # outcome stay readable, because ranks and decisions rest on them after an erasure too.
    sealed_details = models.TextField()
    # When the application was first sent, which settles equal scores and never changes.
    submitted_at = models.DateTimeField()
    evaluated_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["application", "evaluation_sequence"], name="scholarships_evaluation_in_sequence"
            ),
            models.CheckConstraint(
                condition=Q(total_score_bps__lte=FULL_BPS, evaluation_sequence__gte=1)
                & one_of("gate_outcome", GateOutcome),
                name="scholarships_evaluation_known_values",
            ),
            models.CheckConstraint(
                condition=sealed("sealed_details") & filled("sealed_details"),
                name="scholarships_evaluation_text_sealed",
            ),
        ]
        indexes = [models.Index(fields=["rubric_version", "application"], name="scholarships_eval_by_rubric")]

    def __str__(self) -> str:
        return f"Evaluation {self.evaluation_sequence} of application {self.application_id}"


class EligibilityContestRequest(models.Model):
    """An applicant's request that a person look again at a result the rules gave."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.ForeignKey(ScholarshipApplication, on_delete=models.PROTECT, related_name="contests")
    evaluation = models.OneToOneField(EligibilityEvaluation, on_delete=models.PROTECT, related_name="contest")
    # All sealed under the graduate's own key.
    sealed_reasons = models.TextField()
    sealed_applicant_statement = models.TextField()
    sealed_resolution_note = models.TextField(blank=True)
    state = models.CharField(max_length=16, choices=choices(ContestState), default=ContestState.OPEN.value)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    submitted_at = models.DateTimeField(default=timezone.now, editable=False)
    # The last day the law allows for an answer.
    due_on = models.DateField()
    adjudicated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    adjudicated_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=sealed("sealed_reasons", "sealed_applicant_statement", "sealed_resolution_note")
                & filled("sealed_reasons")
                & filled("sealed_applicant_statement"),
                name="scholarships_contest_text_sealed",
            ),
            models.CheckConstraint(
                condition=Q(
                    state=ContestState.OPEN.value,
                    adjudicated_by__isnull=True,
                    adjudicated_at__isnull=True,
                    sealed_resolution_note="",
                )
                | (
                    one_of("state", [ContestState.UPHELD, ContestState.REASSESSED])
                    & Q(adjudicated_by__isnull=False, adjudicated_at__isnull=False)
                    & filled("sealed_resolution_note")
                ),
                name="scholarships_contest_answered_by_someone",
            ),
        ]
        indexes = [models.Index(fields=["state", "due_on"], name="scholarships_contest_due")]

    def __str__(self) -> str:
        return f"Contest {self.id} ({self.state})"

    def resolve(self, state: ContestState, by: AppUser, sealed_note: str, now: datetime) -> None:
        self.state = state.value
        self.adjudicated_by, self.adjudicated_at, self.sealed_resolution_note = by, now, sealed_note
        self.version += 1

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import ExtractYear, Trim, Upper
from django.utils import timezone

from apps.beneficiaries.domain.majority import (
    EARLIEST_BIRTH_YEAR,
    LATEST_BIRTH_YEAR,
    ConsentAction,
    ConsentPurpose,
    GuardianConsentStatus,
    MajorityStatus,
)
from apps.beneficiaries.domain.sponsorship import LONGEST_CONSENT, SponsorshipConsentAction
from apps.beneficiaries.domain.values import (
    BeneficiaryStage,
    BeneficiaryStatus,
    NoteAudience,
    ObservationAudience,
    ObservationTone,
    choices,
    values_of,
)
from apps.platform.db.model_checks import sealed
from apps.platform.domain.errors import ConflictError, PermissionDeniedError, ValidationError
from apps.platform.records import ArchivableRecord, VersionedRecord, archive_state_is_consistent
from apps.schools.models import School

if TYPE_CHECKING:
    from apps.identity.models import AppUser

MAX_NOTE = 4000


class Beneficiary(ArchivableRecord):
    # The database refuses any change to kh_code after the row is created.
    kh_code = models.CharField(max_length=32)
    school = models.ForeignKey(School, on_delete=models.PROTECT, related_name="beneficiaries")
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="beneficiary"
    )
    full_name = models.CharField(max_length=150)
    stage = models.CharField(max_length=32, choices=choices(BeneficiaryStage))
    status = models.CharField(max_length=32, choices=choices(BeneficiaryStatus), default=BeneficiaryStatus.ACTIVE.value)
    level = models.CharField(max_length=32, blank=True)
    county = models.CharField(max_length=64, blank=True)
    case_owner = models.CharField(max_length=150, blank=True)
    last_contact_on = models.DateField(null=True, blank=True)
    # Shown only to the people who confirm someone's age. The year alone is kept when the day is not known.
    date_of_birth = models.DateField(null=True, blank=True)
    birth_year = models.PositiveSmallIntegerField(null=True, blank=True)
    dob_verified_at = models.DateTimeField(null=True, blank=True)
    dob_verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    guardian_consent_status = models.CharField(
        max_length=16, choices=choices(GuardianConsentStatus), default=GuardianConsentStatus.PENDING.value
    )
    guardian_consent_member = models.ForeignKey(
        "FamilyMember", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # The day they came of age by the verified details, not the day that was confirmed.
    attained_majority_at = models.DateTimeField(null=True, blank=True)
    adult_consent_recorded_at = models.DateTimeField(null=True, blank=True)
    # Set when this record was merged as a duplicate: it stays archived and its history is read through the target.
    merged_into = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="merged_sources"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint("kh_code", name="beneficiaries_unique_kh_code"),
            models.CheckConstraint(
                condition=~Q(kh_code="") & Q(kh_code=Upper(Trim("kh_code"))), name="beneficiaries_kh_code_normalized"
            ),
            models.CheckConstraint(
                condition=~Q(full_name="") & Q(full_name=Trim("full_name")), name="beneficiaries_name_present"
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="beneficiaries_version_positive"),
            models.CheckConstraint(
                condition=Q(stage__in=values_of(BeneficiaryStage)) & Q(status__in=values_of(BeneficiaryStatus)),
                name="beneficiaries_known_values",
            ),
            archive_state_is_consistent("beneficiaries_archive_consistent"),
            models.CheckConstraint(
                condition=Q(merged_into__isnull=True)
                | (Q(archived_at__isnull=False) & Q(user__isnull=True) & ~Q(merged_into=F("id"))),
                name="beneficiaries_merged_is_archived",
            ),
            models.CheckConstraint(
                condition=Q(birth_year__isnull=True)
                | Q(birth_year__gte=EARLIEST_BIRTH_YEAR, birth_year__lte=LATEST_BIRTH_YEAR),
                name="beneficiaries_birth_year_range",
            ),
            models.CheckConstraint(
                condition=Q(date_of_birth__isnull=True)
                | (Q(birth_year__isnull=False) & Q(birth_year=ExtractYear("date_of_birth"))),
                name="beneficiaries_birth_details_agree",
            ),
            models.CheckConstraint(
                condition=Q(dob_verified_at__isnull=True, dob_verified_by__isnull=True)
                | (
                    Q(dob_verified_at__isnull=False, dob_verified_by__isnull=False)
                    & (Q(date_of_birth__isnull=False) | Q(birth_year__isnull=False))
                ),
                name="beneficiaries_dob_verified_by_someone",
            ),
            models.CheckConstraint(
                condition=Q(attained_majority_at__isnull=True) | Q(dob_verified_at__isnull=False),
                name="beneficiaries_majority_is_verified",
            ),
            models.CheckConstraint(
                condition=Q(guardian_consent_status__in=values_of(GuardianConsentStatus)),
                name="beneficiaries_known_guardian_consent",
            ),
        ]
        indexes = [
            models.Index(fields=["school", "status", "created_at"], name="beneficiaries_school_status"),
            models.Index(fields=["created_at", "id"], name="beneficiaries_created"),
        ]

    def __str__(self) -> str:
        return self.kh_code

    def require_not_merged(self) -> None:
        if self.merged_into_id is not None:
            raise ConflictError("This record was merged into another one and can no longer change.")

    def restore(self, now: datetime) -> None:
        self.require_not_merged()
        super().restore(now)

    def change_status(
        self, status: BeneficiaryStatus, *, actor: AppUser, effective_on: date, note: str, now: datetime
    ) -> BeneficiaryStatusHistory:
        """Move to ``status`` and append the change to the history."""
        self.require_active()
        if self.status == status.value:
            raise ConflictError("The beneficiary already has this status.")
        previous = self.status
        self.status = status.value
        self.save_revision(("status",), now)
        return self.record_status(previous, actor=actor, effective_on=effective_on, note=note, now=now)

    def record_status(
        self, previous: str, *, actor: AppUser, effective_on: date, note: str, now: datetime
    ) -> BeneficiaryStatusHistory:
        return BeneficiaryStatusHistory.objects.create(
            beneficiary=self,
            from_status=previous,
            to_status=self.status,
            effective_on=effective_on,
            note=note.strip(),
            changed_by=actor,
            created_at=now,
        )

    def link_account(self, user: AppUser, now: datetime) -> None:
        self.require_active()
        if self.user_id == user.pk:
            raise ConflictError("This account is already linked to the beneficiary.")
        if self.user_id is not None:
            raise ConflictError("Another account is linked to this beneficiary. Unlink it first.")
        self.user = user
        self.save_revision(("user",), now)

    def unlink_account(self, now: datetime) -> None:
        if self.user_id is None:
            raise ConflictError("No account is linked to this beneficiary.")
        self.user = None
        self.save_revision(("user",), now)


class BeneficiaryStatusHistory(models.Model):
    """Append-only: the database refuses UPDATE, DELETE and TRUNCATE."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, related_name="status_history")
    # Empty for the status the record started with.
    from_status = models.CharField(max_length=32, choices=choices(BeneficiaryStatus), blank=True)
    to_status = models.CharField(max_length=32, choices=choices(BeneficiaryStatus))
    effective_on = models.DateField()
    # Sealed: written and read through services.sealed_text.
    note = models.TextField(blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(from_status__in=["", *values_of(BeneficiaryStatus)])
                & Q(to_status__in=values_of(BeneficiaryStatus)),
                name="beneficiaries_history_known_status",
            ),
            models.CheckConstraint(condition=~Q(from_status=F("to_status")), name="beneficiaries_history_is_a_change"),
        ]
        indexes = [models.Index(fields=["beneficiary", "-created_at"], name="beneficiaries_history_recent")]

    def __str__(self) -> str:
        return f"{self.beneficiary_id}: {self.from_status or '-'} to {self.to_status}"


class FamilyMember(ArchivableRecord):
    """A relative or guardian. An archived member is one the household no longer counts."""

    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, related_name="family_members")
    full_name = models.CharField(max_length=150)
    relationship = models.CharField(max_length=64)
    is_guardian = models.BooleanField(default=False)
    is_primary_contact = models.BooleanField(default=False)
    phone = models.CharField(max_length=32, blank=True)
    email = models.CharField(max_length=254, blank=True)
    occupation = models.CharField(max_length=128, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=32, blank=True)
    marital_status = models.CharField(max_length=32, blank=True)
    employment_status = models.CharField(max_length=64, blank=True)
    education_level = models.CharField(max_length=64, blank=True)
    monthly_income = models.CharField(max_length=64, blank=True)
    id_number = models.CharField(max_length=32, blank=True)
    notes = models.TextField(blank=True, max_length=MAX_NOTE)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=~Q(full_name="") & ~Q(relationship=""), name="beneficiaries_family_named"),
            archive_state_is_consistent("beneficiaries_family_archive_consistent"),
            models.CheckConstraint(
                condition=Q(is_primary_contact=False) | Q(archived_at__isnull=True),
                name="beneficiaries_family_primary_is_active",
            ),
            models.UniqueConstraint(
                fields=["beneficiary"],
                condition=Q(is_primary_contact=True),
                name="beneficiaries_family_one_primary",
            ),
        ]
        indexes = [models.Index(fields=["beneficiary", "-created_at"], name="beneficiaries_family_recent")]

    def __str__(self) -> str:
        return f"Family member {self.id}"

    def archive(self, actor: AppUser, reason: str, now: datetime) -> None:
        self.require_archivable(reason)
        if self.is_primary_contact:
            self.is_primary_contact = False
            self.save(update_fields=["is_primary_contact"])
        super().archive(actor, reason, now)


class FamilyNote(ArchivableRecord):
    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, related_name="family_notes")
    # Set when the note is about one relative rather than the household.
    member = models.ForeignKey(FamilyMember, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    category = models.CharField(max_length=64, blank=True)
    body = models.TextField(max_length=MAX_NOTE)
    audience = models.CharField(max_length=16, choices=choices(NoteAudience), default=NoteAudience.ALL_STAFF.value)
    noted_on = models.DateField()
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=~Q(body=""), name="beneficiaries_note_has_text"),
            models.CheckConstraint(
                condition=Q(audience__in=values_of(NoteAudience)), name="beneficiaries_note_known_audience"
            ),
            archive_state_is_consistent("beneficiaries_note_archive_consistent"),
        ]
        indexes = [models.Index(fields=["beneficiary", "-created_at"], name="beneficiaries_note_recent")]

    def __str__(self) -> str:
        return f"Family note {self.id}"


class BeneficiaryObservation(ArchivableRecord):
    """What staff observed about a beneficiary. Never readable by the beneficiary's own account."""

    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, related_name="observations")
    # The term observed, when there is one; kept as a plain key because past terms are superseded, not edited.
    academic_record_id = models.UUIDField(null=True, blank=True)
    # Academic year and term of that record, set by the services that return observations
    observed_term: tuple[str, str] | None = None
    tone = models.CharField(max_length=16, choices=choices(ObservationTone))
    title = models.CharField(max_length=150)
    description = models.TextField(blank=True, max_length=MAX_NOTE)
    category = models.CharField(max_length=64, blank=True)
    subject = models.CharField(max_length=64, blank=True)
    audience = models.CharField(
        max_length=16, choices=choices(ObservationAudience), default=ObservationAudience.STAFF.value
    )
    observed_on = models.DateField()
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=~Q(title=""), name="beneficiaries_observation_titled"),
            models.CheckConstraint(
                condition=Q(tone__in=values_of(ObservationTone)) & Q(audience__in=values_of(ObservationAudience)),
                name="beneficiaries_observation_known_values",
            ),
            archive_state_is_consistent("beneficiaries_observation_archive_ok"),
        ]
        indexes = [
            models.Index(fields=["beneficiary", "-created_at"], name="beneficiaries_observed_recent"),
            models.Index(fields=["academic_record_id"], name="beneficiaries_observed_term"),
        ]

    def __str__(self) -> str:
        return f"Observation {self.id}"


class MergeRequestStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    # A record changed after the request, so its approval would act on something nobody reviewed.
    LAPSED = "lapsed", "Lapsed"


class BeneficiaryMergeRequest(models.Model):
    """One person asks for a duplicate (source) to be merged into another record (target); someone else decides."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, related_name="merges_as_source")
    target = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, related_name="merges_as_target")
    source_version = models.PositiveIntegerField()
    target_version = models.PositiveIntegerField()
    reason = models.CharField(max_length=1000)
    status = models.CharField(max_length=16, choices=MergeRequestStatus.choices, default=MergeRequestStatus.PENDING)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    decision_note = models.CharField(max_length=1000, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    decided_at = models.DateTimeField(null=True, blank=True)
    # Ids of the rows that moved, by table, so a mistaken merge can be undone by hand.
    moved = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=~Q(source=F("target")), name="beneficiaries_merge_two_records"),
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True) | ~Q(approved_by=F("requested_by")),
                name="beneficiaries_merge_no_self_approval",
            ),
            models.CheckConstraint(
                condition=Q(status="pending", approved_by__isnull=True, decided_at__isnull=True)
                | Q(status="lapsed", approved_by__isnull=True, decided_at__isnull=False)
                | Q(status__in=["approved", "rejected"], approved_by__isnull=False, decided_at__isnull=False),
                name="beneficiaries_merge_decision_recorded",
            ),
            models.CheckConstraint(condition=~Q(reason=""), name="beneficiaries_merge_has_reason"),
            models.UniqueConstraint(
                fields=["source"], condition=Q(status="pending"), name="beneficiaries_merge_one_pending"
            ),
        ]
        indexes = [models.Index(fields=["status", "-created_at"], name="beneficiaries_merge_queue")]

    def __str__(self) -> str:
        return f"Merge request {self.id} ({self.status})"

    def is_stale(self) -> bool:
        return self.source.version != self.source_version or self.target.version != self.target_version

    def lapse(self, now: datetime) -> None:
        self.status = MergeRequestStatus.LAPSED
        self.decided_at = now
        self.save(update_fields=["status", "decided_at"])

    def decide(self, decider: AppUser, status: MergeRequestStatus, note: str, now: datetime) -> None:
        if decider.pk == self.requested_by_id:
            raise PermissionDeniedError(
                "Someone other than the requester must decide a merge.", details={"policy_id": "pol.no-self-decision"}
            )
        if self.status != MergeRequestStatus.PENDING:
            raise ConflictError("This merge request has already been decided.")
        if status == MergeRequestStatus.REJECTED and not note.strip():
            raise ValidationError("Give a reason for rejecting this merge.")
        self.status = status
        self.approved_by = decider
        self.decision_note = note.strip()
        self.decided_at = now
        self.save(update_fields=["status", "approved_by", "decision_note", "decided_at"])


class MajorityTransitionCase(VersionedRecord):
    """A beneficiary on the way to answering for their own data. Each step is taken by someone else: one person
    confirms the age, another opens the portal, and the new adult gives consent. The answers of an account that was
    linked by mistake stay, and the case goes back to asking the right one."""

    beneficiary = models.OneToOneField(Beneficiary, on_delete=models.PROTECT, related_name="majority_case")
    status = models.CharField(
        max_length=32, choices=choices(MajorityStatus), default=MajorityStatus.PENDING_VERIFICATION.value
    )
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    verification_note = models.TextField(blank=True, max_length=MAX_NOTE)
    # Where the paper or file is kept, never what it says.
    evidence_document_ref = models.CharField(max_length=200, blank=True)
    # Why the portal was opened.
    decision_note = models.TextField(blank=True, max_length=MAX_NOTE)
    invitation = models.OneToOneField(
        "identity.Invitation", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    adult_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    completed_at = models.DateTimeField(null=True, blank=True)
    # How many guardians lost their access when the person gave their own consent.
    guardian_grants_sunset = models.PositiveSmallIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=values_of(MajorityStatus)), name="beneficiaries_majority_known_status"
            ),
            models.CheckConstraint(
                condition=Q(
                    status=MajorityStatus.PENDING_VERIFICATION.value, verified_by__isnull=True, verified_at__isnull=True
                )
                | (
                    ~Q(status=MajorityStatus.PENDING_VERIFICATION.value)
                    & Q(verified_by__isnull=False, verified_at__isnull=False)
                ),
                name="beneficiaries_majority_verified_by_someone",
            ),
            models.CheckConstraint(
                condition=~Q(status=MajorityStatus.PORTAL_INVITED.value) | Q(invitation__isnull=False),
                name="beneficiaries_majority_invited",
            ),
            models.CheckConstraint(
                condition=~Q(status__in=[MajorityStatus.ADULT_CONSENT_PENDING.value, MajorityStatus.COMPLETED.value])
                | Q(adult_user__isnull=False),
                name="beneficiaries_majority_has_account",
            ),
            models.CheckConstraint(
                condition=(Q(status=MajorityStatus.COMPLETED.value) & Q(completed_at__isnull=False))
                | (~Q(status=MajorityStatus.COMPLETED.value) & Q(completed_at__isnull=True)),
                name="beneficiaries_majority_completed_once",
            ),
        ]
        indexes = [models.Index(fields=["status", "-created_at"], name="beneficiaries_majority_queue")]

    def __str__(self) -> str:
        return f"{self.beneficiary_id}: {self.status}"

    def require_status(self, *statuses: MajorityStatus) -> None:
        if self.status not in statuses:
            raise ConflictError(f"This case is already {self.status.replace('_', ' ')}.")


class AdultDataConsentRecord(models.Model):
    """What an adult agreed to or refused. Append-only: the database refuses UPDATE, DELETE and TRUNCATE."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, related_name="adult_consents")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    purpose_code = models.CharField(max_length=32, choices=choices(ConsentPurpose))
    policy_version_code = models.CharField(max_length=32)
    consent_action = models.CharField(max_length=16, choices=choices(ConsentAction))
    # Sealed: written and read through services.sealed_text.
    sealed_note = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(purpose_code__in=values_of(ConsentPurpose))
                & Q(consent_action__in=values_of(ConsentAction))
                & ~Q(policy_version_code=""),
                name="beneficiaries_consent_known_values",
            )
        ]
        indexes = [models.Index(fields=["beneficiary", "-created_at"], name="beneficiaries_consent_recent")]

    def __str__(self) -> str:
        return f"{self.beneficiary_id}: {self.purpose_code} {self.consent_action}"


class BeneficiarySponsorshipConsent(models.Model):
    """What an adult let one donor know about them, or took back. The newest row for a donor is the one that counts.
    Append-only: the database refuses UPDATE, DELETE and TRUNCATE."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, related_name="sponsorship_consents")
    donor_partner = models.ForeignKey("donors.DonorPartner", on_delete=models.PROTECT, related_name="consents")
    policy = models.ForeignKey("donors.NamedSponsorshipPolicy", on_delete=models.PROTECT, related_name="consents")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    # Who took it back for them because they asked. Nobody agrees for somebody else.
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    consent_action = models.CharField(max_length=16, choices=choices(SponsorshipConsentAction))
    cross_border_acknowledged = models.BooleanField(default=False)
    granted_scopes_json = models.JSONField(default=list)
    # Sealed: written and read through services.sealed_text.
    sealed_note = models.TextField(blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(consent_action__in=values_of(SponsorshipConsentAction)),
                name="beneficiaries_sponsorship_known_action",
            ),
            models.CheckConstraint(
                condition=~Q(consent_action=SponsorshipConsentAction.GRANTED.value) | Q(cross_border_acknowledged=True),
                name="beneficiaries_sponsorship_border_told",
            ),
            models.CheckConstraint(
                condition=Q(
                    consent_action=SponsorshipConsentAction.GRANTED.value,
                    expires_at__isnull=False,
                    expires_at__gt=F("created_at"),
                    expires_at__lte=F("created_at") + LONGEST_CONSENT,
                )
                | Q(consent_action=SponsorshipConsentAction.REVOKED.value, expires_at__isnull=True),
                name="beneficiaries_sponsorship_ends",
            ),
            models.CheckConstraint(condition=sealed("sealed_note"), name="beneficiaries_sponsorship_note_sealed"),
            models.CheckConstraint(
                condition=Q(recorded_by__isnull=True) | Q(consent_action=SponsorshipConsentAction.REVOKED.value),
                name="beneficiaries_sponsorship_own_yes",
            ),
        ]
        indexes = [
            models.Index(fields=["beneficiary", "donor_partner", "-created_at"], name="beneficiaries_sponsor_recent")
        ]

    def __str__(self) -> str:
        return f"{self.beneficiary_id}: {self.consent_action}"

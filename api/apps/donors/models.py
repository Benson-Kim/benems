from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import date, datetime, timedelta

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.beneficiaries.domain.sponsorship import ShareField
from apps.beneficiaries.models import Beneficiary, BeneficiarySponsorshipConsent
from apps.donors.domain.values import CODE_PATTERN, PartnerKind, ProgrammeKind, SnapshotStatus
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.platform.db.model_checks import choices, filled, one_of
from apps.platform.domain.errors import ConflictError, PermissionDeniedError, ValidationError
from apps.platform.domain.money import Currency
from apps.platform.records import ArchivableRecord, archive_state_is_consistent

MAX_NAME = 150
MAX_TITLE = 150
MAX_TEXT = 2000
# The largest whole number every client reads exactly.
MAX_MINOR = 9_007_199_254_740_991
DRAFT_LIFETIME = timedelta(days=7)


class NamedSponsorshipPolicy(models.Model):
    """What two custodians agreed a sponsor may ever learn about one adult, and on what legal ground."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=32, unique=True)
    label = models.CharField(max_length=MAX_NAME)
    dpia_reference_code = models.CharField(max_length=64)
    legal_basis_summary = models.TextField(max_length=MAX_TEXT)
    allowed_share_fields_json = models.JSONField()
    adult_only = models.BooleanField(default=True, editable=False)
    proposed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(adult_only=True), name="donors_policy_adults_only"),
            models.CheckConstraint(
                condition=filled("code")
                & filled("label")
                & filled("dpia_reference_code")
                & filled("legal_basis_summary"),
                name="donors_policy_complete",
            ),
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True, approved_at__isnull=True)
                | (Q(approved_by__isnull=False, approved_at__isnull=False) & ~Q(approved_by=F("proposed_by"))),
                name="donors_policy_two_custodians",
            ),
            models.CheckConstraint(
                condition=Q(revoked_by__isnull=True, revoked_at__isnull=True)
                | Q(revoked_by__isnull=False, revoked_at__isnull=False),
                name="donors_policy_revoked_by_someone",
            ),
        ]
        indexes = [models.Index(fields=["-created_at", "-id"], name="donors_policy_newest_idx")]

    def __str__(self) -> str:
        return self.code

    @property
    def is_in_force(self) -> bool:
        return self.approved_at is not None and self.revoked_at is None

    @property
    def allowed_fields(self) -> frozenset[ShareField]:
        return frozenset(ShareField(name) for name in self.allowed_share_fields_json)

    def approve(self, custodian: AppUser, now: datetime) -> None:
        if self.revoked_at is not None:
            raise ConflictError("This policy has ended. Propose a new one.")
        if self.approved_at is not None:
            raise ConflictError("This policy is already approved.")
        self.approved_by = custodian
        self.approved_at = now
        self.save(update_fields=["approved_by", "approved_at"])

    def end(self, custodian: AppUser, now: datetime) -> None:
        if self.revoked_at is not None:
            raise ConflictError("This policy has already ended.")
        self.revoked_by = custodian
        self.revoked_at = now
        self.save(update_fields=["revoked_by", "revoked_at"])


class DonorPartner(ArchivableRecord):
    """Someone who funds programmes. Its key is also the key of its registered scope, so a grant's scope_id can be
    compared with any donor_partner_id column directly. The scope is named by the code, which outlasts the person."""

    id = models.UUIDField(primary_key=True, editable=False)
    scope_kind = models.CharField(max_length=32, default=ScopeType.DONOR_PARTNER.value, editable=False)
    partner_code = models.CharField(max_length=16, unique=True, editable=False)
    display_name = models.CharField(max_length=MAX_NAME)
    partner_kind = models.CharField(max_length=16, choices=choices(PartnerKind))
    contact_email = models.EmailField(max_length=254, blank=True)
    phone = models.CharField(max_length=32, blank=True)
    country_code = models.CharField(max_length=2, blank=True)
    billing_address = models.TextField(max_length=500, blank=True)
    # What staff write about the donor. It never reaches the donor's portal.
    notes = models.TextField(max_length=MAX_TEXT, blank=True)
    allow_named_sponsorship = models.BooleanField(default=False)
    sponsorship_policy = models.ForeignKey(
        NamedSponsorshipPolicy, on_delete=models.PROTECT, null=True, blank=True, related_name="partners"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(scope_kind=ScopeType.DONOR_PARTNER.value), name="donors_partner_scope_kind"
            ),
            models.CheckConstraint(condition=Q(partner_code__regex=CODE_PATTERN), name="donors_partner_code_shape"),
            models.CheckConstraint(condition=filled("display_name"), name="donors_partner_name_present"),
            models.CheckConstraint(condition=one_of("partner_kind", PartnerKind), name="donors_partner_known_kind"),
            models.CheckConstraint(
                condition=Q(country_code="") | Q(country_code__regex=r"^[A-Z]{2}$"), name="donors_partner_country_shape"
            ),
            models.CheckConstraint(
                condition=Q(allow_named_sponsorship=False) | Q(sponsorship_policy__isnull=False),
                name="donors_partner_sponsorship_needs_policy",
            ),
            archive_state_is_consistent("donors_partner_archive_consistent"),
        ]
        indexes = [models.Index(fields=["-created_at", "-id"], name="donors_partner_newest_idx")]

    def __str__(self) -> str:
        return self.partner_code

    def set_named_sponsorship(self, policy: NamedSponsorshipPolicy | None, now: datetime) -> None:
        """Allow it under a policy, or stop it when there is none."""
        self.require_active()
        if policy is not None and not policy.is_in_force:
            raise ConflictError("Two custodians must approve this policy before a donor can use it.")
        self.allow_named_sponsorship = policy is not None
        self.sponsorship_policy = policy
        self.save_revision(("allow_named_sponsorship", "sponsorship_policy"), now)


class DonorFundedProgrammeLink(models.Model):
    """One programme a donor pays for, under a title that may be shown to them."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    donor_partner = models.ForeignKey(DonorPartner, on_delete=models.PROTECT, related_name="funded_programmes")
    programme_kind = models.CharField(max_length=32, choices=choices(ProgrammeKind))
    # The key of a record in the app that owns programmes of that kind.
    programme_id = models.UUIDField()
    programme_public_title = models.CharField(max_length=MAX_TITLE)
    currency = models.CharField(max_length=3, choices=choices(Currency))
    committed_minor = models.BigIntegerField()
    active_from = models.DateField()
    active_until = models.DateField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=one_of("programme_kind", ProgrammeKind) & one_of("currency", Currency),
                name="donors_programme_known_values",
            ),
            models.CheckConstraint(condition=filled("programme_public_title"), name="donors_programme_title_present"),
            models.CheckConstraint(
                condition=Q(committed_minor__gt=0, committed_minor__lte=MAX_MINOR), name="donors_programme_amount"
            ),
            models.CheckConstraint(
                condition=Q(active_until__isnull=True) | Q(active_until__gte=F("active_from")),
                name="donors_programme_ends_after_start",
            ),
            models.UniqueConstraint(
                fields=["donor_partner", "programme_kind", "programme_id", "active_from"],
                name="donors_programme_once_per_start",
            ),
            # Lets a snapshot repeat whose programme it counts, checked by one composite key.
            models.UniqueConstraint(fields=["id", "donor_partner"], name="donors_programme_id_partner"),
        ]
        indexes = [models.Index(fields=["programme_kind", "programme_id"], name="donors_programme_target_idx")]

    def __str__(self) -> str:
        return f"{self.programme_kind} {self.programme_id}"

    def end(self, last_day: date) -> None:
        if last_day < self.active_from:
            raise ValidationError("The last day cannot come before the first.")
        self.active_until = last_day
        self.save(update_fields=["active_until"])


class DonorProgrammeMilestone(models.Model):
    """News about a funded programme as a whole. It never names or describes a person."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    funded_programme = models.ForeignKey(DonorFundedProgrammeLink, on_delete=models.PROTECT, related_name="milestones")
    title = models.CharField(max_length=MAX_TITLE)
    summary = models.TextField(max_length=MAX_TEXT, blank=True)
    due_on = models.DateField(null=True, blank=True)
    reached_on = models.DateField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [models.CheckConstraint(condition=filled("title"), name="donors_milestone_title_present")]
        indexes = [models.Index(fields=["funded_programme", "created_at"], name="donors_milestone_order_idx")]

    def __str__(self) -> str:
        return f"Milestone {self.id}"

    def reach(self, day: date) -> None:
        if self.reached_on is not None:
            raise ConflictError("This milestone is already marked as reached.")
        self.reached_on = day
        self.save(update_fields=["reached_on"])


class DonorImpactSnapshot(models.Model):
    """Figures about one funded programme as of one moment. Hidden values are never stored, so nothing here can
    reveal them. Every snapshot is compared with all earlier ones, whichever donor or public page they were for and
    whatever became of them, so any selection of snapshots can be published in any order."""

    Status = SnapshotStatus

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    donor_partner = models.ForeignKey(DonorPartner, on_delete=models.PROTECT, related_name="impact_snapshots")
    funded_programme = models.ForeignKey(DonorFundedProgrammeLink, on_delete=models.PROTECT, related_name="snapshots")
    title = models.CharField(max_length=MAX_TITLE)
    coverage = models.TextField()
    definition_version = models.CharField(max_length=32)
    figures = models.JSONField()
    status = models.CharField(max_length=16, choices=choices(SnapshotStatus), default=SnapshotStatus.DRAFT.value)
    prepared_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    prepared_at = models.DateTimeField(default=timezone.now, editable=False)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(published_by__isnull=True) | ~Q(published_by=F("prepared_by")),
                name="donors_snapshot_second_person",
            ),
            models.CheckConstraint(
                condition=Q(
                    status=SnapshotStatus.PUBLISHED.value, published_by__isnull=False, published_at__isnull=False
                )
                | Q(
                    status__in=[SnapshotStatus.DRAFT.value, SnapshotStatus.DISCARDED.value],
                    published_by__isnull=True,
                    published_at__isnull=True,
                ),
                name="donors_snapshot_published_complete",
            ),
        ]
        indexes = [
            models.Index(fields=["donor_partner", "-prepared_at", "id"], name="donors_snapshot_newest_idx"),
            models.Index(fields=["status", "prepared_at"], name="donors_snapshot_status_idx"),
        ]

    def __str__(self) -> str:
        return f"Donor figures {self.id} ({self.status})"

    def has_lapsed(self, now: datetime) -> bool:
        return self.status == SnapshotStatus.DRAFT and self.prepared_at + DRAFT_LIFETIME <= now

    def publish(self, publisher: AppUser, now: datetime) -> None:
        if publisher.pk == self.prepared_by_id:
            raise PermissionDeniedError(
                "Someone else must publish figures you prepared.", details={"policy_id": "pol.no-self-decision"}
            )
        self._require_draft(now)
        self.status = SnapshotStatus.PUBLISHED.value
        self.published_by = publisher
        self.published_at = now
        self.save(update_fields=["status", "published_by", "published_at"])

    def discard(self, now: datetime) -> None:
        self._require_draft(now)
        self.lapse()

    def lapse(self) -> None:
        self.status = SnapshotStatus.DISCARDED.value
        self.save(update_fields=["status"])

    def _require_draft(self, now: datetime) -> None:
        if self.status != SnapshotStatus.DRAFT or self.has_lapsed(now):
            raise ConflictError("These figures are no longer a draft.")


class DonorSnapshotCohort(models.Model):
    """Who was counted, as keyed hashes, each with the positions of the shown figures that counted them.
    Later figures are compared with it, so it stays even when a draft is discarded: its figures were read."""

    snapshot = models.OneToOneField(
        DonorImpactSnapshot, on_delete=models.PROTECT, primary_key=True, related_name="cohort"
    )
    members = models.JSONField()

    def __str__(self) -> str:
        return f"People counted in {self.snapshot_id}"


# Which words of a card each permission covers.
CARD_FIELDS = {
    ShareField.FIRST_NAME: "display_first_name",
    ShareField.PROGRAMME_STAGE: "programme_stage_label",
    ShareField.NARRATIVE: "approved_narrative",
}


class ApprovedSponsorshipCard(models.Model):
    """The few words one sponsor reads about one adult. It stands on one consent and falls with it."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    donor_partner = models.ForeignKey(DonorPartner, on_delete=models.PROTECT, related_name="sponsorship_cards")
    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, related_name="sponsorship_cards")
    consent = models.ForeignKey(BeneficiarySponsorshipConsent, on_delete=models.PROTECT, related_name="cards")
    display_first_name = models.CharField(max_length=60, blank=True)
    programme_stage_label = models.CharField(max_length=100, blank=True)
    approved_narrative = models.TextField(max_length=MAX_TEXT, blank=True)
    prepared_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    published_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True, published_at__isnull=True)
                | (Q(approved_by__isnull=False, published_at__isnull=False) & ~Q(approved_by=F("prepared_by"))),
                name="donors_card_second_person",
            ),
            models.CheckConstraint(
                condition=filled("display_first_name") | filled("programme_stage_label") | filled("approved_narrative"),
                name="donors_card_says_something",
            ),
            models.UniqueConstraint(
                fields=["donor_partner", "beneficiary"],
                condition=Q(revoked_at__isnull=True),
                name="donors_card_one_active",
            ),
        ]
        indexes = [models.Index(fields=["donor_partner", "-created_at", "-id"], name="donors_card_newest_idx")]

    def __str__(self) -> str:
        return f"Sponsorship card {self.id}"

    def shows_more_than(self, granted: Collection[str]) -> bool:
        return any(getattr(self, column) and field.value not in granted for field, column in CARD_FIELDS.items())

    def approve(self, approver: AppUser, now: datetime) -> None:
        if approver.pk == self.prepared_by_id:
            raise PermissionDeniedError(
                "Someone else must approve a card you prepared.", details={"policy_id": "pol.no-self-decision"}
            )
        if self.revoked_at is not None:
            raise ConflictError("This card was withdrawn. Prepare a new one.")
        if self.published_at is not None:
            raise ConflictError("This card is already approved.")
        self.approved_by = approver
        self.published_at = now
        self.save(update_fields=["approved_by", "published_at"])

    def withdraw(self, now: datetime) -> None:
        """Final: showing it again takes a new card and, after a revocation, a new consent."""
        if self.revoked_at is None:
            self.revoked_at = now
            self.save(update_fields=["revoked_at"])

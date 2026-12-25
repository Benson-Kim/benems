from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.finance.domain import rules
from apps.finance.domain.enums import AllocationStatus, RecipientKind, SupportKind
from apps.finance.models._event import EventRecord, names_an_event
from apps.finance.models.budgets import EventBudgetLine
from apps.finance.models.fields import UuidListField
from apps.identity.models import AppUser
from apps.platform.db.model_checks import choices, filled, one_of, sealed
from apps.platform.domain.money import Currency
from apps.platform.records import ArchivableRecord, archive_state_is_consistent
from apps.platform.services.personal_data import ERASED_TEXT

# What an allocation says in words. For one student it is kept under that student's key.
SEALED_TEXT = ("description", "withdrawal_reason", "archive_reason")
_WITHDRAWAL = ("withdrawn_by", "withdrawn_at", "withdrawal_reason")

_NOT_APPROVED = Q(approved_by__isnull=True, approved_at__isnull=True)
_APPROVED = Q(approved_by__isnull=False, approved_at__isnull=False)
_NOT_PAID = Q(disbursed_by__isnull=True, disbursed_at__isnull=True, disbursement_reference="")
_PAID = Q(disbursed_by__isnull=False, disbursed_at__isnull=False)


def _unreadable() -> Q:
    """Sealed, or the marker for someone whose key is gone and whose text can no longer be sealed."""
    condition = Q()
    for name in SEALED_TEXT:
        condition &= sealed(name) | Q(**{name: ERASED_TEXT})
    return condition


class MissionAllocation(EventRecord, ArchivableRecord):
    """Money set aside on a mission for one student, a school or a need. Whoever wrote or changed it cannot
    approve it, and neither they nor the approver can pay it. A paid allocation never changes again."""

    budget_line = models.ForeignKey(
        EventBudgetLine, on_delete=models.PROTECT, null=True, blank=True, related_name="allocations"
    )
    recipient_kind = models.CharField(max_length=16, choices=choices(RecipientKind))
    beneficiary = models.ForeignKey(
        "beneficiaries.Beneficiary",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mission_allocations",
    )
    school = models.ForeignKey("schools.School", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    need_label = models.CharField(max_length=rules.MAX_NEED, blank=True)
    recipient_count = models.PositiveIntegerField(null=True, blank=True)
    support_kind = models.CharField(max_length=16, choices=choices(SupportKind))
    description = models.TextField()
    currency = models.CharField(max_length=3, choices=choices(Currency))
    amount_minor = models.BigIntegerField()
    status = models.CharField(max_length=16, choices=choices(AllocationStatus), default=AllocationStatus.DRAFT.value)
    # Only ever grows, so somebody who drafted it once can never approve it later.
    drafted_by_ids = UuidListField(default=list, editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    withdrawn_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    withdrawal_reason = models.TextField(blank=True)
    disbursed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    disbursed_at = models.DateTimeField(null=True, blank=True)
    disbursement_reference = models.CharField(max_length=rules.MAX_REFERENCE, blank=True)
    # Sealed text is longer than what was typed.
    archive_reason = models.TextField(blank=True)

    class Meta:
        constraints = [
            names_an_event("finance_allocation_names_an_event"),
            models.CheckConstraint(
                condition=one_of("recipient_kind", RecipientKind)
                & one_of("support_kind", SupportKind)
                & one_of("currency", Currency)
                & one_of("status", AllocationStatus),
                name="finance_allocation_known_values",
            ),
            models.CheckConstraint(
                condition=Q(
                    recipient_kind=RecipientKind.BENEFICIARY.value,
                    beneficiary__isnull=False,
                    school__isnull=True,
                    need_label="",
                    recipient_count__isnull=True,
                )
                | Q(
                    recipient_kind=RecipientKind.SCHOOL.value,
                    beneficiary__isnull=True,
                    school__isnull=False,
                    need_label="",
                    recipient_count__isnull=False,
                    recipient_count__gt=0,
                )
                | (
                    Q(
                        recipient_kind=RecipientKind.NEED.value,
                        beneficiary__isnull=True,
                        school__isnull=True,
                        recipient_count__isnull=False,
                        recipient_count__gt=0,
                    )
                    & filled("need_label")
                ),
                name="finance_allocation_one_recipient",
            ),
            models.CheckConstraint(condition=filled("description"), name="finance_allocation_description_present"),
            models.CheckConstraint(
                condition=~Q(recipient_kind=RecipientKind.BENEFICIARY.value) | _unreadable(),
                name="finance_allocation_text_sealed",
            ),
            models.CheckConstraint(
                condition=Q(amount_minor__gt=0, amount_minor__lte=rules.MAX_MINOR),
                name="finance_allocation_amount_in_range",
            ),
            models.UniqueConstraint(
                fields=["event_id", "beneficiary", "support_kind"],
                condition=Q(recipient_kind=RecipientKind.BENEFICIARY.value, archived_at__isnull=True),
                name="finance_allocation_one_active_beneficiary_support",
            ),
            models.UniqueConstraint(fields=["id", "event_id", "currency"], name="finance_allocation_id_event_currency"),
            models.CheckConstraint(
                condition=(Q(status=AllocationStatus.DRAFT.value) & _NOT_APPROVED & _NOT_PAID)
                | (Q(status=AllocationStatus.APPROVED.value, archived_at__isnull=True) & _APPROVED & _NOT_PAID)
                | (Q(status=AllocationStatus.DISBURSED.value, archived_at__isnull=True) & _APPROVED & _PAID),
                name="finance_allocation_state_recorded",
            ),
            models.CheckConstraint(
                condition=Q(disbursed_by__isnull=True) | ~Q(disbursed_by=F("approved_by")),
                name="finance_allocation_paid_by_another",
            ),
            models.CheckConstraint(
                condition=Q(withdrawn_by__isnull=True, withdrawn_at__isnull=True, withdrawal_reason="")
                | Q(withdrawn_by__isnull=False, withdrawn_at__isnull=False) & filled("withdrawal_reason"),
                name="finance_allocation_withdrawal_recorded",
            ),
            archive_state_is_consistent("finance_allocation_archive_state"),
        ]
        indexes = [
            models.Index(fields=["event_id", "-created_at", "-id"], name="finance_allocation_by_event"),
        ]

    def __str__(self) -> str:
        return f"MissionAllocation {self.id}"

    @property
    def names_a_student(self) -> bool:
        return self.recipient_kind == RecipientKind.BENEFICIARY.value

    @property
    def recipient(self) -> rules.Recipient:
        return rules.Recipient(
            RecipientKind(self.recipient_kind),
            beneficiary_id=self.beneficiary_id,
            school_id=self.school_id,
            need_label=self.need_label,
            recipient_count=self.recipient_count,
        )

    def redraft(self, changes: Mapping[str, object], by: AppUser, now: datetime) -> tuple[str, ...]:
        """Apply the changes and count whoever made them among the drafters. Returns what changed."""
        self.require_active()
        rules.check_draft(AllocationStatus(self.status), "changing")
        changed = self.apply(changes)
        if changed:
            self.drafted_by_ids = rules.with_drafter(self.drafted_by_ids, by.pk)
            self.save_revision((*changed, "drafted_by_ids"), now)
        return changed

    def approve(self, by: AppUser, now: datetime) -> None:
        self.require_active()
        self.status = rules.move_allocation(AllocationStatus(self.status), AllocationStatus.APPROVED).value
        self.approved_by = by
        self.approved_at = now
        self.withdrawn_by = None
        self.withdrawn_at = None
        self.withdrawal_reason = ""
        self.save_revision(("status", "approved_by", "approved_at", *_WITHDRAWAL), now)

    def withdraw_approval(self, by: AppUser, kept_reason: str, now: datetime) -> None:
        """``kept_reason`` is the reason as it is stored, which is sealed when it is about a student."""
        self.status = rules.move_allocation(AllocationStatus(self.status), AllocationStatus.DRAFT).value
        self.approved_by = None
        self.approved_at = None
        self.withdrawn_by = by
        self.withdrawn_at = now
        self.withdrawal_reason = kept_reason
        self.save_revision(("status", "approved_by", "approved_at", *_WITHDRAWAL), now)

    def disburse(self, by: AppUser, reference: str, now: datetime) -> None:
        self.require_active()
        self.status = rules.move_allocation(AllocationStatus(self.status), AllocationStatus.DISBURSED).value
        self.disbursed_by = by
        self.disbursed_at = now
        self.disbursement_reference = reference
        self.save_revision(("status", "disbursed_by", "disbursed_at", "disbursement_reference"), now)

    def require_archivable(self, reason: str) -> str:
        rules.check_draft(AllocationStatus(self.status), "archiving")
        return super().require_archivable(reason)

from __future__ import annotations

from datetime import datetime

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.finance.domain import rules
from apps.finance.domain.enums import RefundStatus
from apps.finance.domain.errors import InvalidTransitionError
from apps.finance.models.movements import FundMovement
from apps.finance.models.pools import FundPool
from apps.identity.models import AppUser
from apps.platform.db.model_checks import choices, filled, one_of
from apps.platform.records import VersionedRecord

_UNCONFIRMED = Q(confirmed_by__isnull=True, confirmed_at__isnull=True, movement__isnull=True)
_CONFIRMED = Q(confirmed_by__isnull=False, confirmed_at__isnull=False, movement__isnull=False)
_STANDING = Q(rejected_by__isnull=True, rejected_at__isnull=True, rejection_reason="")
_REJECTED = Q(rejected_by__isnull=False, rejected_at__isnull=False) & filled("rejection_reason")


class FundPoolRefund(VersionedRecord):
    """Money that one person says came back from a payment. It moves nothing until a second person has found it on the
    bank statement."""

    fund_pool = models.ForeignKey(FundPool, on_delete=models.PROTECT, related_name="refunds")
    # The movement that left the pool.
    payment = models.ForeignKey(FundMovement, on_delete=models.PROTECT, related_name="refund_records")
    amount_minor = models.BigIntegerField()
    reference = models.CharField(max_length=rules.MAX_REFERENCE, blank=True)
    status = models.CharField(max_length=16, choices=choices(RefundStatus), default=RefundStatus.WAITING.value)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)
    # The movement that brought the money back into the pool.
    movement = models.OneToOneField(
        FundMovement, on_delete=models.PROTECT, null=True, blank=True, related_name="refund_record"
    )
    rejected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    rejected_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=rules.MAX_TEXT, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_minor__gt=0, amount_minor__lte=rules.MAX_MINOR),
                name="finance_refund_amount_in_range",
            ),
            models.CheckConstraint(condition=one_of("status", RefundStatus), name="finance_refund_known_status"),
            models.CheckConstraint(
                condition=Q(confirmed_by__isnull=True) | ~Q(confirmed_by=F("recorded_by")),
                name="finance_refund_confirmed_by_another",
            ),
            models.CheckConstraint(
                condition=(Q(status=RefundStatus.WAITING.value) & _UNCONFIRMED & _STANDING)
                | (Q(status=RefundStatus.CONFIRMED.value) & _CONFIRMED & _STANDING)
                | (Q(status=RefundStatus.REJECTED.value) & _UNCONFIRMED & _REJECTED),
                name="finance_refund_state_recorded",
            ),
        ]
        indexes = [models.Index(fields=["fund_pool", "-created_at", "-id"], name="finance_refund_by_pool")]

    def __str__(self) -> str:
        return f"FundPoolRefund {self.id}"

    def require_waiting(self) -> None:
        if self.status == RefundStatus.CONFIRMED.value:
            raise InvalidTransitionError("This refund is confirmed already.")
        if self.status == RefundStatus.REJECTED.value:
            raise InvalidTransitionError("This refund was turned down. Record it again if the money came after all.")

    def confirm(self, movement: FundMovement, by: AppUser, now: datetime) -> None:
        self.require_waiting()
        self.status = RefundStatus.CONFIRMED.value
        self.movement = movement
        self.confirmed_by = by
        self.confirmed_at = now
        self.save_revision(("status", "movement", "confirmed_by", "confirmed_at"), now)

    def reject(self, by: AppUser, reason: str, now: datetime) -> None:
        self.require_waiting()
        self.status = RefundStatus.REJECTED.value
        self.rejected_by = by
        self.rejected_at = now
        self.rejection_reason = reason
        self.save_revision(("status", "rejected_by", "rejected_at", "rejection_reason"), now)

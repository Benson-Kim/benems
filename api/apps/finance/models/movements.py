from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.finance.domain import rules
from apps.finance.domain.enums import MovementKind
from apps.finance.models.allocations import MissionAllocation
from apps.finance.models.pools import FundPool, FundPoolWithdrawal
from apps.identity.domain.roles import ScopeType
from apps.platform.db.model_checks import choices, one_of
from apps.platform.domain.money import Currency

_IN_A_POOL = Q(fund_pool__isnull=False, event_id__isnull=True, event_scope_kind__isnull=True)
_ON_AN_EVENT = Q(fund_pool__isnull=True, event_id__isnull=False, event_scope_kind=ScopeType.EVENT.value)


def _leg(kind: MovementKind, source: str = "") -> Q:
    """A leg of this kind names the record it belongs to and no other. Only a refund names a payment as well."""
    names = {f"{name}__isnull": name != source for name in ("allocation", "withdrawal", "fx_transfer")}
    is_refund = kind in {MovementKind.POOL_REFUND, MovementKind.ALLOCATION_REFUND}
    return Q(kind=kind.value, refunds__isnull=not is_refund, **names)


class FundMovement(models.Model):
    """One leg of a movement of money, written once and never changed.

    A payment from a pool to an allocation has two legs that cancel out. Only the pool's leg names the pool and
    only the event's leg names the event, so people who see the event never learn which pool paid. An exchange has two
    legs in different currencies, one for each pool. A refund has the legs of the payment it takes back, each the other
    way round."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    transfer_group_id = models.UUIDField(db_index=True)
    kind = models.CharField(max_length=24, choices=choices(MovementKind))
    fund_pool = models.ForeignKey(FundPool, on_delete=models.PROTECT, null=True, blank=True, related_name="movements")
    event_id = models.UUIDField(null=True, blank=True)
    # NULL beside a NULL event, so the composite key skips the pool's legs.
    event_scope_kind = models.CharField(max_length=32, null=True, blank=True)  # noqa: DJ001
    allocation = models.ForeignKey(
        MissionAllocation, on_delete=models.PROTECT, null=True, blank=True, related_name="movements"
    )
    withdrawal = models.ForeignKey(
        FundPoolWithdrawal, on_delete=models.PROTECT, null=True, blank=True, related_name="movements"
    )
    fx_transfer = models.ForeignKey(
        "finance.FXConversionTransfer", on_delete=models.PROTECT, null=True, blank=True, related_name="movements"
    )
    # The leg of the payment, of the same pool or the same event, that this money came back from.
    refunds = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="refunded_by")
    currency = models.CharField(max_length=3, choices=choices(Currency))
    delta_minor = models.BigIntegerField()
    reference = models.CharField(max_length=rules.MAX_REFERENCE, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=one_of("kind", MovementKind) & one_of("currency", Currency),
                name="finance_movement_known_values",
            ),
            models.CheckConstraint(
                condition=~Q(delta_minor=0) & Q(delta_minor__gte=-rules.MAX_MINOR, delta_minor__lte=rules.MAX_MINOR),
                name="finance_movement_delta_in_range",
            ),
            models.CheckConstraint(
                condition=(_leg(MovementKind.POOL_DEPOSIT) & Q(delta_minor__gt=0) & _IN_A_POOL)
                | (_leg(MovementKind.POOL_WITHDRAWAL, "withdrawal") & Q(delta_minor__lt=0) & _IN_A_POOL)
                | (_leg(MovementKind.POOL_ALLOCATION_DEBIT, "allocation") & Q(delta_minor__lt=0) & _IN_A_POOL)
                | (_leg(MovementKind.ALLOCATION_DISBURSEMENT, "allocation") & Q(delta_minor__gt=0) & _ON_AN_EVENT)
                | (_leg(MovementKind.POOL_REFUND, "withdrawal") & Q(delta_minor__gt=0) & _IN_A_POOL)
                | (_leg(MovementKind.POOL_REFUND, "allocation") & Q(delta_minor__gt=0) & _IN_A_POOL)
                | (_leg(MovementKind.ALLOCATION_REFUND, "allocation") & Q(delta_minor__lt=0) & _ON_AN_EVENT)
                | (_leg(MovementKind.FX_TRANSFER_OUT, "fx_transfer") & Q(delta_minor__lt=0) & _IN_A_POOL)
                | (_leg(MovementKind.FX_TRANSFER_IN, "fx_transfer") & Q(delta_minor__gt=0) & _IN_A_POOL),
                name="finance_movement_leg_shape",
            ),
            models.UniqueConstraint(
                fields=["allocation"],
                condition=Q(kind=MovementKind.ALLOCATION_DISBURSEMENT.value),
                name="finance_movement_one_disbursement",
            ),
            models.UniqueConstraint(
                fields=["allocation"],
                condition=Q(kind=MovementKind.POOL_ALLOCATION_DEBIT.value),
                name="finance_movement_one_debit",
            ),
            models.UniqueConstraint(
                fields=["withdrawal"],
                condition=Q(kind=MovementKind.POOL_WITHDRAWAL.value),
                name="finance_movement_one_withdrawal",
            ),
            models.UniqueConstraint(
                fields=["fx_transfer", "kind"],
                condition=Q(fx_transfer__isnull=False),
                name="finance_movement_one_exchange_leg",
            ),
        ]
        indexes = [
            models.Index(fields=["fund_pool", "-recorded_at", "-id"], name="finance_movement_by_pool"),
            models.Index(fields=["event_id", "-recorded_at", "-id"], name="finance_movement_by_event"),
        ]

    def __str__(self) -> str:
        return f"FundMovement {self.id}"

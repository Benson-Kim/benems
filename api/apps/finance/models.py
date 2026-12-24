from __future__ import annotations

import uuid
from enum import StrEnum

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower, Trim
from django.utils import timezone

from apps.finance.domain.allocations import EFFECTS, AllocationStatus, MovementKind
from apps.finance.domain.money import CURRENCY_CHOICES, Currency
from apps.finance.fields import UuidListField
from apps.identity.domain.roles import ScopeType
from apps.identity.models import ScopeNode
from apps.missions.models import MissionTrip, ProgrammeEvent
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.records import VersionedRecord

_KNOWN_CURRENCY = Q(currency__in=sorted(c.value for c in Currency))


def assert_moves_money(amount_minor: int) -> None:
    """A movement below zero would run its effect backwards, past the checks made for its kind."""
    if amount_minor <= 0:
        raise ValidationError("The amount must be more than zero.")


class BudgetCategory(StrEnum):
    TRAVEL = "TRAVEL"
    ACCOMMODATION = "ACCOMMODATION"
    MEALS = "MEALS"
    VENUE = "VENUE"
    MATERIALS = "MATERIALS"
    SUPPORT = "SUPPORT"
    OTHER = "OTHER"


class RecipientKind(StrEnum):
    BENEFICIARY = "BENEFICIARY"
    SCHOOL = "SCHOOL"
    NEED = "NEED"


class SupportKind(StrEnum):
    SCHOLARSHIP = "SCHOLARSHIP"
    SUPPORT = "SUPPORT"


class FundPool(VersionedRecord):
    """Money the organization holds in one currency. Reserved and spent amounts never exceed it."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=128)
    currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES)
    pool_balance_minor = models.BigIntegerField(default=0)
    reserved_minor = models.BigIntegerField(default=0)
    spent_minor = models.BigIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("name"), name="finance_pool_unique_name"),
            models.UniqueConstraint(fields=["id", "currency"], name="finance_pool_id_currency"),
            models.CheckConstraint(condition=_KNOWN_CURRENCY, name="finance_pool_known_currency"),
            models.CheckConstraint(
                condition=Q(pool_balance_minor__gte=0, reserved_minor__gte=0, spent_minor__gte=0),
                name="finance_pool_amounts_not_negative",
            ),
            models.CheckConstraint(
                condition=Q(pool_balance_minor__gte=F("spent_minor") + F("reserved_minor")),
                name="finance_pool_never_overdrawn",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.currency})"

    @property
    def available_minor(self) -> int:
        return self.pool_balance_minor - self.reserved_minor - self.spent_minor

    def post_movement(self, kind: MovementKind, amount_minor: int) -> None:
        assert_moves_money(amount_minor)
        effect = EFFECTS[kind]
        change = effect.balance - effect.reserved - effect.spent
        if change < 0 and self.available_minor < amount_minor:
            raise ConflictError("The fund pool does not have enough money available.")
        self.pool_balance_minor += effect.balance * amount_minor
        self.reserved_minor += effect.reserved * amount_minor
        self.spent_minor += effect.spent * amount_minor


class EventBudgetLine(VersionedRecord):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event = models.ForeignKey(ProgrammeEvent, on_delete=models.PROTECT, related_name="budget_lines")
    currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES)
    # A composite key on (fund_pool_id, currency) refuses a pool in another currency.
    fund_pool = models.ForeignKey(
        FundPool, on_delete=models.PROTECT, null=True, blank=True, related_name="budget_lines"
    )
    category = models.CharField(max_length=16, choices=[(c.value, c.value) for c in BudgetCategory])
    description = models.CharField(max_length=200)
    planned_minor = models.BigIntegerField()
    reserved_minor = models.BigIntegerField(default=0)
    spent_minor = models.BigIntegerField(default=0)

    class Meta:
        constraints = [
            # The target of the allocation's composite key, so an allocation shares its line's event and currency.
            models.UniqueConstraint(fields=["id", "event", "currency"], name="finance_line_id_event_currency"),
            models.CheckConstraint(condition=_KNOWN_CURRENCY, name="finance_line_known_currency"),
            models.CheckConstraint(
                condition=Q(category__in=sorted(c.value for c in BudgetCategory)), name="finance_line_known_category"
            ),
            models.CheckConstraint(
                condition=Q(planned_minor__gt=0, reserved_minor__gte=0, spent_minor__gte=0),
                name="finance_line_amounts_not_negative",
            ),
            models.CheckConstraint(
                condition=Q(planned_minor__gte=F("spent_minor") + F("reserved_minor")),
                name="finance_line_within_plan",
            ),
            models.CheckConstraint(
                condition=Q(fund_pool__isnull=False) | Q(reserved_minor=0, spent_minor=0),
                name="finance_line_money_needs_pool",
            ),
        ]
        indexes = [models.Index(fields=["event", "created_at", "id"], name="finance_line_event_idx")]

    def __str__(self) -> str:
        return f"{self.description} ({self.currency})"

    def post_movement(self, kind: MovementKind, amount_minor: int) -> None:
        assert_moves_money(amount_minor)
        effect = EFFECTS[kind]
        reserved = self.reserved_minor + effect.reserved * amount_minor
        spent = self.spent_minor + effect.spent * amount_minor
        if reserved + spent > self.planned_minor:
            raise ConflictError("The budget line does not have enough left in its plan.")
        self.reserved_minor, self.spent_minor = reserved, spent


class MissionAllocation(VersionedRecord):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # A mission trip shares its event's id, so this column is the event id of the composite key below.
    mission = models.ForeignKey(MissionTrip, on_delete=models.PROTECT, db_column="event_id", related_name="allocations")
    currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES)
    # A composite key on (budget_line_id, event_id, currency) refuses a line of another event or currency.
    budget_line = models.ForeignKey(EventBudgetLine, on_delete=models.PROTECT, related_name="allocations")
    amount_minor = models.BigIntegerField()
    purpose = models.CharField(max_length=300)
    support_kind = models.CharField(max_length=16, choices=[(k.value, k.value) for k in SupportKind])
    recipient_kind = models.CharField(max_length=16, choices=[(k.value, k.value) for k in RecipientKind])
    beneficiary_id = models.UUIDField(null=True, blank=True)
    school = models.ForeignKey(ScopeNode, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    # SCHOOL with a school and NULL without: a composite key on (school_id, school_kind) refuses other scopes.
    school_kind = models.CharField(max_length=32, null=True, blank=True)  # noqa: DJ001
    need = models.CharField(max_length=80, blank=True)
    people_count = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(
        max_length=16, choices=[(s.value, s.value) for s in AllocationStatus], default=AllocationStatus.DRAFT.value
    )
    # Everyone who changed the terms of the draft. The database only ever lets this list grow.
    contributor_user_ids = UuidListField()
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="allocations_approved"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    closed_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=_KNOWN_CURRENCY, name="finance_allocation_known_currency"),
            models.CheckConstraint(condition=Q(amount_minor__gt=0), name="finance_allocation_amount_positive"),
            models.CheckConstraint(
                condition=Q(
                    status__in=sorted(s.value for s in AllocationStatus),
                    support_kind__in=sorted(k.value for k in SupportKind),
                ),
                name="finance_allocation_known_values",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status__in=[AllocationStatus.APPROVED.value, AllocationStatus.PAID.value])
                    & Q(approved_by__isnull=False, approved_at__isnull=False)
                )
                | (
                    Q(status__in=[AllocationStatus.DRAFT.value, AllocationStatus.DISCARDED.value])
                    & Q(approved_by__isnull=True, approved_at__isnull=True)
                )
                | Q(status=AllocationStatus.REVERSED.value, approved_by__isnull=False, approved_at__isnull=False),
                name="finance_allocation_approver_recorded",
            ),
            models.CheckConstraint(
                condition=Q(
                    status__in=[
                        AllocationStatus.DRAFT.value,
                        AllocationStatus.APPROVED.value,
                        AllocationStatus.PAID.value,
                    ],
                    closed_reason="",
                )
                | (
                    Q(
                        status__in=[AllocationStatus.REVERSED.value, AllocationStatus.DISCARDED.value],
                        closed_reason=Trim(F("closed_reason")),
                    )
                    & ~Q(closed_reason="")
                ),
                name="finance_allocation_reason_when_closed",
            ),
            models.CheckConstraint(
                condition=Q(
                    recipient_kind=RecipientKind.BENEFICIARY.value,
                    beneficiary_id__isnull=False,
                    school__isnull=True,
                    school_kind__isnull=True,
                    need="",
                    people_count__isnull=True,
                )
                | Q(
                    recipient_kind=RecipientKind.SCHOOL.value,
                    beneficiary_id__isnull=True,
                    school__isnull=False,
                    school_kind__isnull=False,
                    school_kind=ScopeType.SCHOOL.value,
                    need="",
                    people_count__isnull=False,
                    people_count__gt=0,
                )
                | (
                    Q(
                        recipient_kind=RecipientKind.NEED.value,
                        beneficiary_id__isnull=True,
                        school__isnull=True,
                        school_kind__isnull=True,
                        people_count__isnull=False,
                        people_count__gt=0,
                    )
                    & ~Q(need="")
                ),
                name="finance_allocation_recipient_matches_kind",
            ),
            models.UniqueConstraint(
                fields=["mission", "beneficiary_id", "support_kind"],
                condition=Q(beneficiary_id__isnull=False)
                & Q(
                    status__in=[
                        AllocationStatus.DRAFT.value,
                        AllocationStatus.APPROVED.value,
                        AllocationStatus.PAID.value,
                    ]
                ),
                name="finance_one_live_allocation_per_student",
            ),
        ]
        indexes = [models.Index(fields=["mission", "created_at", "id"], name="finance_allocation_event_idx")]

    def __str__(self) -> str:
        return f"{self.currency} {self.amount_minor} ({self.status})"


class FundMovement(models.Model):
    """Append-only: every change to a pool's balances. The balances equal the sum of these rows."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    fund_pool = models.ForeignKey(FundPool, on_delete=models.PROTECT, related_name="movements")
    budget_line = models.ForeignKey(
        EventBudgetLine, on_delete=models.PROTECT, null=True, blank=True, related_name="movements"
    )
    allocation = models.ForeignKey(
        MissionAllocation, on_delete=models.PROTECT, null=True, blank=True, related_name="movements"
    )
    kind = models.CharField(max_length=16, choices=[(k.value, k.value) for k in MovementKind])
    amount_minor = models.BigIntegerField()
    reason = models.CharField(max_length=300, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(amount_minor__gt=0), name="finance_movement_amount_positive"),
            models.CheckConstraint(
                condition=Q(
                    kind__in=[MovementKind.DEPOSIT.value, MovementKind.WITHDRAWAL.value],
                    budget_line__isnull=True,
                    allocation__isnull=True,
                )
                | Q(
                    kind__in=[
                        MovementKind.RESERVE.value,
                        MovementKind.RELEASE.value,
                        MovementKind.SPEND.value,
                        MovementKind.REFUND.value,
                    ],
                    budget_line__isnull=False,
                    allocation__isnull=False,
                ),
                name="finance_movement_names_its_allocation",
            ),
            # Each step happens to an allocation at most once, whatever the caller repeats.
            models.UniqueConstraint(
                fields=["allocation", "kind"],
                condition=Q(allocation__isnull=False),
                name="finance_movement_once_per_step",
            ),
        ]
        indexes = [models.Index(fields=["fund_pool", "created_at", "id"], name="finance_movement_pool_idx")]

    def __str__(self) -> str:
        return f"{self.kind} {self.amount_minor}"

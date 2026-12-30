from __future__ import annotations

import uuid
from datetime import datetime

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.finance.domain.budget_governance import EncumbranceEventKind, EncumbranceSourceType, Reservation
from apps.finance.domain.rules import MAX_MINOR, MAX_TEXT
from apps.finance.models.budgets_governance import BudgetLine
from apps.finance.models.pools import FundPool
from apps.platform.db.model_checks import choices, filled, one_of
from apps.platform.domain.money import Currency
from apps.platform.records import VersionedRecord


class BudgetEncumbrance(VersionedRecord):
    """Money of one pool promised under one budget line. It is active while anything is left of it."""

    budget_line = models.ForeignKey(BudgetLine, on_delete=models.PROTECT, related_name="encumbrances")
    fund_pool = models.ForeignKey(FundPool, on_delete=models.PROTECT, related_name="encumbrances")
    currency = models.CharField(max_length=3, choices=choices(Currency))
    source_type = models.CharField(max_length=24, choices=choices(EncumbranceSourceType))
    source_id = models.UUIDField()
    description = models.CharField(max_length=MAX_TEXT)
    original_minor = models.BigIntegerField()
    remaining_minor = models.BigIntegerField()
    disbursed_minor = models.BigIntegerField(default=0)
    released_minor = models.BigIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=one_of("source_type", EncumbranceSourceType) & one_of("currency", Currency),
                name="finance_encumbrance_known_values",
            ),
            models.CheckConstraint(condition=filled("description"), name="finance_encumbrance_described"),
            models.CheckConstraint(
                condition=Q(
                    original_minor__gt=0,
                    original_minor__lte=MAX_MINOR,
                    remaining_minor__gte=0,
                    disbursed_minor__gte=0,
                    released_minor__gte=0,
                    original_minor=F("remaining_minor") + F("disbursed_minor") + F("released_minor"),
                ),
                name="finance_encumbrance_adds_up",
            ),
            models.UniqueConstraint(
                fields=["source_type", "source_id", "budget_line", "fund_pool"],
                condition=Q(remaining_minor__gt=0),
                name="finance_encumbrance_once_a_source",
            ),
        ]
        indexes = [models.Index(fields=["budget_line", "-created_at", "-id"], name="finance_encumbrance_by_line")]

    def __str__(self) -> str:
        return f"BudgetEncumbrance {self.id}"

    def take(self, kind: EncumbranceEventKind, amount_minor: int, now: datetime) -> None:
        held = Reservation(self.original_minor, self.remaining_minor, self.disbursed_minor, self.released_minor)
        after = held.take(kind, amount_minor)
        changed = self.apply(
            {
                "remaining_minor": after.remaining_minor,
                "disbursed_minor": after.disbursed_minor,
                "released_minor": after.released_minor,
            }
        )
        self.save_revision(changed, now)


class EncumbranceEvent(models.Model):
    """One step in the life of an encumbrance, never changed or taken back."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    encumbrance = models.ForeignKey(BudgetEncumbrance, on_delete=models.PROTECT, related_name="events")
    kind = models.CharField(max_length=16, choices=choices(EncumbranceEventKind))
    amount_minor = models.BigIntegerField()
    reason = models.CharField(max_length=MAX_TEXT, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=one_of("kind", EncumbranceEventKind), name="finance_encumbranceevent_known_kind"
            ),
            models.CheckConstraint(
                condition=Q(amount_minor__gt=0, amount_minor__lte=MAX_MINOR),
                name="finance_encumbranceevent_amount_in_range",
            ),
        ]
        indexes = [models.Index(fields=["encumbrance", "recorded_at", "id"], name="finance_encumbranceevent_order")]

    def __str__(self) -> str:
        return f"EncumbranceEvent {self.id}"

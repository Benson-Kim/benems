from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower, Trim

from apps.finance.domain import rules
from apps.finance.domain.enums import BudgetCategory, RecordKind
from apps.finance.models._event import EventRecord, names_an_event
from apps.platform.db.model_checks import choices, filled, one_of
from apps.platform.domain.money import Currency
from apps.platform.records import ArchivableRecord, archive_state_is_consistent


class EventBudgetLine(EventRecord, ArchivableRecord):
    category = models.CharField(max_length=16, choices=choices(BudgetCategory))
    description = models.CharField(max_length=rules.MAX_TEXT)
    currency = models.CharField(max_length=3, choices=choices(Currency))
    planned_minor = models.BigIntegerField()
    # The committee's ceiling that payments on this line count against.
    governance_line = models.ForeignKey(
        "finance.BudgetLine", on_delete=models.PROTECT, null=True, blank=True, related_name="event_lines"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            names_an_event("finance_line_names_an_event"),
            models.UniqueConstraint(fields=["id", "event_id", "currency"], name="finance_line_id_event_currency"),
            models.CheckConstraint(
                condition=one_of("category", BudgetCategory) & one_of("currency", Currency),
                name="finance_line_known_values",
            ),
            models.CheckConstraint(condition=filled("description"), name="finance_line_description_present"),
            models.CheckConstraint(
                condition=Q(planned_minor__gt=0, planned_minor__lte=rules.MAX_MINOR),
                name="finance_line_planned_in_range",
            ),
            archive_state_is_consistent("finance_line_archive_state"),
        ]
        indexes = [models.Index(fields=["event_id", "created_at", "id"], name="finance_line_by_event")]

    def __str__(self) -> str:
        return f"EventBudgetLine {self.id}"


class FinancialRecord(EventRecord, ArchivableRecord):
    """One expense or one sum received on an event, with the receipt that proves it."""

    budget_line = models.ForeignKey(
        EventBudgetLine, on_delete=models.PROTECT, null=True, blank=True, related_name="records"
    )
    kind = models.CharField(max_length=8, choices=choices(RecordKind))
    description = models.CharField(max_length=rules.MAX_TEXT)
    counterparty = models.CharField(max_length=rules.MAX_COUNTERPARTY)
    reference = models.CharField(max_length=rules.MAX_REFERENCE, blank=True)
    currency = models.CharField(max_length=3, choices=choices(Currency))
    amount_minor = models.BigIntegerField()
    occurred_on = models.DateField()
    receipt_document = models.ForeignKey(
        "documents.Document", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            names_an_event("finance_record_names_an_event"),
            models.CheckConstraint(
                condition=one_of("kind", RecordKind) & one_of("currency", Currency), name="finance_record_known_values"
            ),
            models.CheckConstraint(
                condition=filled("description") & filled("counterparty"), name="finance_record_text_present"
            ),
            models.CheckConstraint(
                condition=Q(amount_minor__gt=0, amount_minor__lte=rules.MAX_MINOR),
                name="finance_record_amount_in_range",
            ),
            models.CheckConstraint(
                condition=Q(kind=RecordKind.EXPENSE.value) | Q(budget_line__isnull=True),
                name="finance_record_only_expenses_use_lines",
            ),
            models.UniqueConstraint(
                "event_id",
                Lower(Trim("reference")),
                condition=Q(archived_at__isnull=True) & filled("reference"),
                name="finance_record_unique_ref_per_event",
            ),
            # Archived records count too, so archiving one never frees its receipt for a second claim.
            models.UniqueConstraint(
                fields=["receipt_document"],
                condition=Q(receipt_document__isnull=False),
                name="finance_record_unique_receipt",
            ),
            archive_state_is_consistent("finance_record_archive_state"),
        ]
        indexes = [
            models.Index(fields=["event_id", "-occurred_on", "-id"], name="finance_record_by_event"),
        ]

    def __str__(self) -> str:
        return f"FinancialRecord {self.id}"

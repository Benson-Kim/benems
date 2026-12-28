from __future__ import annotations

import uuid
from datetime import date, datetime

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.platform.db.model_checks import choices, filled, one_of, sealed
from apps.platform.domain.money import Currency
from apps.scholarships.domain.enums import (
    AwardAction,
    AwardState,
    DatePrecision,
    DecisionOutcome,
    DecisionSource,
    HoldKind,
)
from apps.scholarships.domain.rules import AwardFacts, AwardMove, AwardTerms
from apps.scholarships.models.applications import ScholarshipApplication
from apps.scholarships.models.reviews import ScholarshipReview

_HELD_FROM = (AwardState.PENDING_ACTIVATION, AwardState.ACTIVE)


class ScholarshipDecision(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.ForeignKey(ScholarshipApplication, on_delete=models.PROTECT, related_name="decisions")
    revision_number = models.PositiveIntegerField()
    outcome = models.CharField(max_length=16, choices=choices(DecisionOutcome))
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    supporting_review = models.ForeignKey(
        ScholarshipReview, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    decided_on = models.DateField(null=True, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    date_precision = models.CharField(max_length=24, choices=choices(DatePrecision))
    source = models.CharField(max_length=24, choices=choices(DecisionSource))
    provenance_ref = models.TextField(blank=True)
    reason = models.TextField()
    supersedes = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="superseded_by"
    )
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["application", "revision_number"], name="scholarships_decision_once"),
            models.UniqueConstraint(fields=["id", "application"], name="scholarships_decision_key"),
            models.UniqueConstraint(
                fields=["supersedes"],
                condition=Q(supersedes__isnull=False),
                name="scholarships_decision_superseded_once",
            ),
            models.CheckConstraint(
                condition=Q(supersedes__isnull=True) | ~Q(supersedes=F("id")),
                name="scholarships_decision_not_own_successor",
            ),
            models.CheckConstraint(
                condition=~Q(source=DecisionSource.PORTAL.value)
                | Q(
                    decided_by__isnull=False,
                    supporting_review__isnull=False,
                    date_precision=DatePrecision.EXACT_TIMESTAMP.value,
                    decided_at__isnull=False,
                    decided_on__isnull=True,
                ),
                name="scholarships_decision_recorded_here",
            ),
            models.CheckConstraint(
                condition=~Q(source=DecisionSource.HISTORICAL_IMPORT.value)
                | (Q(decided_by__isnull=True) & filled("provenance_ref")),
                name="scholarships_decision_imported",
            ),
            models.CheckConstraint(
                condition=Q(
                    date_precision=DatePrecision.EXACT_TIMESTAMP.value,
                    decided_at__isnull=False,
                    decided_on__isnull=True,
                )
                | Q(date_precision=DatePrecision.DATE.value, decided_at__isnull=True, decided_on__isnull=False)
                | Q(date_precision=DatePrecision.UNKNOWN.value, decided_at__isnull=True, decided_on__isnull=True),
                name="scholarships_decision_date_precision",
            ),
            models.CheckConstraint(
                condition=one_of("outcome", DecisionOutcome) & one_of("source", DecisionSource),
                name="scholarships_decision_known_values",
            ),
            models.CheckConstraint(
                condition=sealed("reason", "provenance_ref"), name="scholarships_decision_text_sealed"
            ),
        ]

    def __str__(self) -> str:
        return f"Decision {self.id}"


class ScholarshipAward(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.OneToOneField(ScholarshipApplication, on_delete=models.PROTECT, related_name="award")
    effective_decision = models.ForeignKey(ScholarshipDecision, on_delete=models.PROTECT, related_name="+")
    state = models.CharField(max_length=24, choices=choices(AwardState), default=AwardState.PENDING_ACTIVATION.value)
    hold_kind = models.CharField(max_length=24, choices=choices(HoldKind), blank=True)
    pre_hold_state = models.CharField(max_length=24, choices=choices(AwardState), blank=True)
    activated_at = models.DateTimeField(null=True, blank=True)
    starts_on = models.DateField(null=True, blank=True)
    ends_on = models.DateField(null=True, blank=True)
    amount_minor = models.BigIntegerField(null=True, blank=True)
    currency = models.CharField(max_length=3, choices=choices(Currency), blank=True)
    conditions = models.TextField(blank=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(ends_on__isnull=True) | Q(starts_on__isnull=True) | Q(ends_on__gte=F("starts_on")),
                name="scholarships_award_ends_after_start",
            ),
            models.CheckConstraint(
                condition=Q(amount_minor__isnull=True, currency="")
                | (Q(amount_minor__isnull=False, amount_minor__gt=0) & one_of("currency", Currency)),
                name="scholarships_award_amount_and_currency",
            ),
            models.CheckConstraint(
                condition=(
                    Q(state=AwardState.ON_HOLD.value)
                    & one_of("hold_kind", [HoldKind.MANUAL, HoldKind.RECONSIDERATION])
                    & one_of("pre_hold_state", _HELD_FROM)
                )
                | (~Q(state=AwardState.ON_HOLD.value) & Q(hold_kind="", pre_hold_state="")),
                name="scholarships_award_hold_recorded",
            ),
            models.CheckConstraint(
                condition=~Q(state=AwardState.ACTIVE.value)
                | (
                    Q(activated_at__isnull=False, starts_on__isnull=False, ends_on__isnull=False) & filled("conditions")
                ),
                name="scholarships_award_active_is_complete",
            ),
            models.CheckConstraint(
                condition=~Q(state=AwardState.COMPLETED.value) | Q(activated_at__isnull=False),
                name="scholarships_award_completed_was_active",
            ),
            models.CheckConstraint(
                condition=~Q(state=AwardState.PENDING_ACTIVATION.value) | Q(activated_at__isnull=True),
                name="scholarships_award_pending_never_active",
            ),
            models.CheckConstraint(
                condition=one_of("state", AwardState) & Q(version__gte=1), name="scholarships_award_known_values"
            ),
            models.CheckConstraint(condition=sealed("conditions"), name="scholarships_award_text_sealed"),
        ]
        indexes = [
            models.Index(fields=["state", "starts_on", "ends_on"], name="scholarships_award_state_idx"),
            models.Index(fields=["-created_at", "-id"], name="scholarships_award_newest_idx"),
        ]

    def __str__(self) -> str:
        return f"Award {self.id} ({self.state})"

    @staticmethod
    def running(today: date) -> Q:
        """Awards someone holds on this day."""
        return Q(state=AwardState.ACTIVE.value, starts_on__lte=today, ends_on__gte=today)

    @property
    def terms(self) -> AwardTerms:
        return AwardTerms(self.starts_on, self.ends_on, self.amount_minor, self.currency, self.conditions)

    @property
    def facts(self) -> AwardFacts:
        return AwardFacts(
            state=AwardState(self.state),
            terms=self.terms,
            hold_kind=HoldKind(self.hold_kind),
            pre_hold_state=AwardState(self.pre_hold_state) if self.pre_hold_state else None,
            activated_at=self.activated_at,
        )

    def apply(self, move: AwardMove, now: datetime) -> None:
        self.state = move.state.value
        self.hold_kind = move.hold_kind.value
        self.pre_hold_state = move.pre_hold_state.value if move.pre_hold_state else ""
        self.activated_at = move.activated_at
        self.touch(now)

    def set_terms(self, terms: AwardTerms, now: datetime) -> None:
        self.starts_on, self.ends_on = terms.starts_on, terms.ends_on
        self.amount_minor, self.currency = terms.amount_minor, terms.currency
        self.conditions = terms.conditions
        self.touch(now)

    def touch(self, now: datetime) -> None:
        self.version += 1
        self.updated_at = now


class AwardTransition(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    award = models.ForeignKey(ScholarshipAward, on_delete=models.PROTECT, related_name="transitions")
    sequence = models.PositiveIntegerField()
    from_state = models.CharField(max_length=24, choices=choices(AwardState), blank=True)
    to_state = models.CharField(max_length=24, choices=choices(AwardState))
    action = models.CharField(max_length=24, choices=choices(AwardAction))
    reason = models.TextField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    related_decision = models.ForeignKey(
        ScholarshipDecision, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["award", "sequence"], name="scholarships_transition_sequence"),
            models.CheckConstraint(
                condition=Q(
                    sequence=1,
                    action=AwardAction.CREATE.value,
                    from_state="",
                    to_state=AwardState.PENDING_ACTIVATION.value,
                )
                | (Q(sequence__gt=1) & ~Q(action=AwardAction.CREATE.value) & one_of("from_state", AwardState)),
                name="scholarships_transition_starts_with_create",
            ),
            models.CheckConstraint(
                condition=one_of("to_state", AwardState) & one_of("action", AwardAction),
                name="scholarships_transition_known_values",
            ),
            models.CheckConstraint(condition=sealed("reason"), name="scholarships_transition_text_sealed"),
        ]

    def __str__(self) -> str:
        return f"{self.action} #{self.sequence}"

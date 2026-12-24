from __future__ import annotations

import uuid
from datetime import datetime

from django.conf import settings
from django.db import models
from django.db.models import F, Q, QuerySet
from django.utils import timezone

from apps.platform.domain.text import normalize_label
from apps.scholarships.domain.enums import CycleState
from apps.scholarships.domain.rules import MAX_REQUIRED_REVIEWS, PROGRAMME_CODE, CycleFacts, programme_date
from apps.scholarships.models._checks import choices, one_of


def cycle_label_key(label: str) -> str:
    """One key per name, so two cycles cannot differ only in case or spacing."""
    return normalize_label(label).casefold()[:64]


class ScholarshipCycle(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    programme_code = models.CharField(max_length=16, default=PROGRAMME_CODE)
    label = models.CharField(max_length=64)
    normalized_label = models.CharField(max_length=64, unique=True)
    state = models.CharField(max_length=16, choices=choices(CycleState), default=CycleState.DRAFT.value)
    opens_on = models.DateField(null=True, blank=True)
    closes_on = models.DateField(null=True, blank=True)
    min_required_reviews = models.PositiveSmallIntegerField(default=1)
    required_checklist_keys = models.JSONField(default=list, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(programme_code=PROGRAMME_CODE), name="scholarships_cycle_known_programme"
            ),
            models.CheckConstraint(
                condition=Q(min_required_reviews__gte=1, min_required_reviews__lte=MAX_REQUIRED_REVIEWS),
                name="scholarships_cycle_review_count",
            ),
            models.CheckConstraint(
                condition=Q(opens_on__isnull=True) | Q(closes_on__isnull=True) | Q(opens_on__lte=F("closes_on")),
                name="scholarships_cycle_opens_before_it_closes",
            ),
            models.CheckConstraint(condition=one_of("state", CycleState), name="scholarships_cycle_known_state"),
            models.CheckConstraint(condition=Q(version__gte=1), name="scholarships_cycle_version_positive"),
        ]
        indexes = [models.Index(fields=["state", "closes_on"], name="scholarships_cycle_state_idx")]

    def __str__(self) -> str:
        return self.label

    @property
    def facts(self) -> CycleFacts:
        return CycleFacts(CycleState(self.state), self.opens_on, self.closes_on)

    @classmethod
    def taking_applications(cls, now: datetime) -> QuerySet[ScholarshipCycle]:
        """The cycles for which ``CycleFacts.takes_applications`` holds, so a limited list is filled only with these."""
        today = programme_date(now)
        return cls.objects.filter(
            Q(opens_on__isnull=True) | Q(opens_on__lte=today),
            Q(closes_on__isnull=True) | Q(closes_on__gte=today),
            state=CycleState.OPEN.value,
        )

    def touch(self, now: datetime) -> None:
        self.version += 1
        self.updated_at = now

    def move_to(self, state: CycleState, now: datetime) -> None:
        self.state = state.value
        self.touch(now)

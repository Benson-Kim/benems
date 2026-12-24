from __future__ import annotations

import uuid
from datetime import date, datetime

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.identity.models import AppUser
from apps.teams.domain.enums import DutyScopeType, DutyType
from apps.teams.models._checks import choices, in_order, one_of
from apps.teams.models.members import TeamMember


class DutyAssignment(models.Model):
    """A named duty and who holds it. It gives no access to anything."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    member = models.ForeignKey(TeamMember, on_delete=models.PROTECT, related_name="duties")
    duty = models.CharField(max_length=32, choices=choices(DutyType))
    scope_type = models.CharField(max_length=32, choices=choices(DutyScopeType))
    scope_id = models.UUIDField(null=True, blank=True)
    from_date = models.DateField(null=True, blank=True)
    until_date = models.DateField(null=True, blank=True)
    handover_to_member = models.ForeignKey(
        TeamMember, on_delete=models.PROTECT, null=True, blank=True, related_name="duties_received"
    )
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=one_of("duty", DutyType), name="teams_duty_known"),
            models.CheckConstraint(condition=one_of("scope_type", DutyScopeType), name="teams_duty_known_scope"),
            models.CheckConstraint(
                condition=Q(scope_type=DutyScopeType.ORGANIZATION.value, scope_id__isnull=True)
                | (~Q(scope_type=DutyScopeType.ORGANIZATION.value) & Q(scope_id__isnull=False)),
                name="teams_duty_scope_named",
            ),
            models.CheckConstraint(condition=in_order("from_date", "until_date"), name="teams_duty_dates_in_order"),
            models.CheckConstraint(
                condition=Q(handover_to_member__isnull=True) | ~Q(handover_to_member=F("member")),
                name="teams_duty_handed_to_someone_else",
            ),
            models.CheckConstraint(
                condition=Q(handover_to_member__isnull=True) | Q(until_date__isnull=False),
                name="teams_duty_handover_has_a_last_day",
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="teams_duty_version_positive"),
        ]
        indexes = [
            models.Index(fields=["-created_at", "-id"], name="teams_duty_newest_idx"),
            models.Index(fields=["scope_type", "scope_id"], name="teams_duty_scope_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.duty}:{self.pk}"

    def hand_over(self, to: TeamMember, until_date: date, by: AppUser, now: datetime) -> None:
        self.handover_to_member = to
        self.until_date = until_date
        self.touch(by, now)

    def touch(self, by: AppUser, now: datetime) -> None:
        self.version += 1
        self.updated_by = by
        self.updated_at = now

from __future__ import annotations

import uuid
from datetime import datetime

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.missions.domain.enums import LogisticsCategory, LogisticsState, ReminderKind, ReminderStatus
from apps.missions.domain.rules import MAX_LABEL, PACK_LIFETIME
from apps.missions.models._checks import at_most, choice, count, one_of, trimmed
from apps.missions.models.events import ProgrammeEvent
from apps.platform.records import VersionedRecord
from apps.teams.models import TeamMember


class LogisticsItem(VersionedRecord):
    event = models.ForeignKey(ProgrammeEvent, on_delete=models.PROTECT, editable=False, related_name="logistics")
    category = choice(LogisticsCategory)
    label = models.CharField(max_length=MAX_LABEL)
    required_quantity = count()
    confirmed_quantity = count()
    unit = models.CharField(max_length=32, blank=True, default="")
    responsible = models.ForeignKey(TeamMember, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    state = choice(LogisticsState, LogisticsState.DRAFT)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=one_of("category", LogisticsCategory), name="missions_logistics_known_category"
            ),
            models.CheckConstraint(condition=one_of("state", LogisticsState), name="missions_logistics_known_state"),
            models.CheckConstraint(condition=trimmed("label"), name="missions_logistics_label_present_and_trimmed"),
            models.CheckConstraint(
                condition=at_most("required_quantity") & at_most("confirmed_quantity"),
                name="missions_logistics_plausible_quantities",
            ),
        ]
        indexes = [models.Index(fields=["event", "category", "id"], name="missions_logistics_event_idx")]

    def __str__(self) -> str:
        return self.label


class ProgrammeReminderIntent(models.Model):
    """A reminder that is due for one revision of the plan. When the plan moves, those not yet sent are suppressed
    and new ones take their place, so nobody is reminded of a date that no longer holds."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event = models.ForeignKey(ProgrammeEvent, on_delete=models.PROTECT, related_name="reminders")
    kind = choice(ReminderKind)
    subject_id = models.UUIDField()
    programme_revision = models.PositiveIntegerField()
    due_at = models.DateTimeField()
    status = choice(ReminderStatus, ReminderStatus.PENDING)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    settled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["event", "kind", "subject_id", "programme_revision"], name="missions_reminder_once"
            ),
            models.CheckConstraint(condition=one_of("kind", ReminderKind), name="missions_reminder_known_kind"),
            models.CheckConstraint(condition=one_of("status", ReminderStatus), name="missions_reminder_known_status"),
        ]
        indexes = [
            models.Index(
                fields=["due_at", "id"],
                condition=Q(status=ReminderStatus.PENDING.value),
                name="missions_reminder_due_idx",
            )
        ]

    def __str__(self) -> str:
        return str(self.pk)


class OperationsPackTicket(models.Model):
    """One person's copy of a mission's plan, as it stood when they asked, for a day at most."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event = models.ForeignKey(ProgrammeEvent, on_delete=models.PROTECT, related_name="packs")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    purpose = models.CharField(max_length=300)
    programme_revision = models.PositiveIntegerField()
    snapshot_json = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    download_count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(expires_at__gt=F("created_at"), expires_at__lte=F("created_at") + PACK_LIFETIME),
                name="missions_pack_expires_within_a_day",
            ),
            models.CheckConstraint(
                condition=Q(revoked_at__isnull=False) | ~Q(snapshot_json={}), name="missions_pack_emptied_when_revoked"
            ),
        ]
        indexes = [models.Index(fields=["event", "requested_by", "-created_at"], name="missions_pack_requester_idx")]

    def __str__(self) -> str:
        return str(self.pk)

    def is_open(self, now: datetime) -> bool:
        return self.revoked_at is None and self.expires_at > now

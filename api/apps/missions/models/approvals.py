from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.missions.domain.enums import ApprovalCategory, ApprovalOutcome, ScheduleField, ScheduleSubject
from apps.missions.models._checks import choice, one_of
from apps.missions.models.events import ProgrammeEvent


class PlanApproval(models.Model):
    """A decision about one plan, named by its revision and its digest. Nobody changes or removes one: a new
    decision is a new row. It holds no free text, because that could never be erased."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event = models.ForeignKey(ProgrammeEvent, on_delete=models.PROTECT, related_name="approvals")
    category = choice(ApprovalCategory)
    outcome = choice(ApprovalOutcome)
    programme_revision = models.PositiveIntegerField()
    programme_digest = models.CharField(max_length=64)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    decided_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=one_of("category", ApprovalCategory), name="missions_approval_known_kind"),
            models.CheckConstraint(
                condition=one_of("outcome", ApprovalOutcome), name="missions_approval_known_outcome"
            ),
            models.CheckConstraint(
                condition=Q(programme_digest__regex=r"^[0-9a-f]{64}$"), name="missions_approval_digest_format"
            ),
        ]
        indexes = [models.Index(fields=["event", "-decided_at", "-id"], name="missions_approval_latest_idx")]

    def __str__(self) -> str:
        return str(self.pk)


class ScheduleChange(models.Model):
    """One line of the schedule's history: what moved, from when to when. Nobody changes or removes one."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event = models.ForeignKey(ProgrammeEvent, on_delete=models.PROTECT, related_name="schedule_changes")
    programme_revision = models.PositiveIntegerField()
    subject_kind = choice(ScheduleSubject)
    subject_id = models.UUIDField()
    field = choice(ScheduleField)
    from_value = models.CharField(max_length=32, blank=True, default="")
    to_value = models.CharField(max_length=32, blank=True, default="")
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=one_of("subject_kind", ScheduleSubject), name="missions_schedule_known_subject"
            ),
            models.CheckConstraint(condition=one_of("field", ScheduleField), name="missions_schedule_known_field"),
        ]
        indexes = [models.Index(fields=["event", "-changed_at", "-id"], name="missions_schedule_latest_idx")]

    def __str__(self) -> str:
        return str(self.pk)

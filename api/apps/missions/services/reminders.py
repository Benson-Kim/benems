"""Handing due reminders over to be sent."""

from __future__ import annotations

import uuid
from datetime import datetime

from django.db.models import F

from apps.missions.domain.enums import ReminderStatus
from apps.missions.models import ProgrammeEvent, ProgrammeReminderIntent
from apps.missions.services.context import ProgrammeStep, before_locking, before_locking_records
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

REMINDER_DUE = "mission.reminder.due"
_BATCH = 100


def queue_due_reminders(*, now: datetime) -> int:
    """The programme is locked first, as every change to it does, so a reminder of a plan that is just being moved
    is either suppressed or never read."""
    queued = 0
    with rls_transaction(SYSTEM_CONTEXT):
        due = (
            ProgrammeReminderIntent.objects.filter(status=ReminderStatus.PENDING.value, due_at__lte=now)
            .order_by("due_at", "pk")
            .values_list("event_id", flat=True)[:_BATCH]
        )
        roots = ProgrammeEvent.objects.select_for_update(no_key=True, skip_locked=True, of=("self",))
        before_locking(ProgrammeStep.ROOT)
        for root in roots.filter(pk__in=set(due), archived_at__isnull=True).order_by("pk"):
            ready = ProgrammeReminderIntent.objects.filter(
                event=root,
                status=ReminderStatus.PENDING.value,
                due_at__lte=now,
                programme_revision=F("event__programme_revision"),
            )
            before_locking_records("reminders")
            for reminder in ready.select_for_update(of=("self",)).order_by("pk"):
                reminder.status = ReminderStatus.QUEUED.value
                reminder.settled_at = now
                reminder.save(update_fields=["status", "settled_at"])
                enqueue_outbox_event(
                    REMINDER_DUE,
                    {
                        "reminder_id": str(reminder.pk),
                        "event_id": str(root.pk),
                        "subject_id": str(reminder.subject_id),
                        "kind": reminder.kind,
                    },
                )
                queued += 1
    return queued


def is_still_due(reminder_id: uuid.UUID) -> bool:
    """Asked right before sending: the plan may have moved while the message waited."""
    with rls_transaction(SYSTEM_CONTEXT):
        return ProgrammeReminderIntent.objects.filter(pk=reminder_id, status=ReminderStatus.QUEUED.value).exists()

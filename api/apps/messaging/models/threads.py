from __future__ import annotations

import uuid
from datetime import datetime

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary

MAX_MESSAGE = 4000


class MessageThread(models.Model):
    """A conversation between one graduate and staff."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, related_name="message_threads")
    subject = models.CharField(max_length=150)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    last_message_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.CheckConstraint(condition=~Q(subject=""), name="messaging_thread_has_subject")]
        indexes = [
            models.Index(fields=["beneficiary", "-created_at"], name="messaging_thread_recent"),
            models.Index(fields=["last_message_at", "id"], name="messaging_thread_activity"),
        ]

    def __str__(self) -> str:
        return f"Thread {self.id}"


class ThreadMessage(models.Model):
    """Append-only: the database refuses UPDATE, DELETE and TRUNCATE."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    thread = models.ForeignKey(MessageThread, on_delete=models.PROTECT, related_name="messages")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    # Which side wrote it, kept with the message because the author's role can change later.
    from_staff = models.BooleanField()
    # Sealed: written and read through beneficiaries.services.sealed_text.
    body = models.TextField()
    # Whose key sealed the body. A merge moves the conversation to another record, and the body cannot follow.
    sealed_for = models.UUIDField()
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [models.CheckConstraint(condition=~Q(body=""), name="messaging_message_has_text")]
        indexes = [models.Index(fields=["thread", "-created_at"], name="messaging_message_recent")]

    def __str__(self) -> str:
        return f"Message {self.id}"


class ThreadInboxState(models.Model):
    """Where one person stands with a thread: what they have read and whether they filed it away."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    thread = models.ForeignKey(MessageThread, on_delete=models.PROTECT, related_name="inbox_states")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    read_at = models.DateTimeField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["thread", "user"], name="messaging_inbox_one_per_person")]

    def __str__(self) -> str:
        return f"Inbox state {self.id}"

    def has_read(self, last_message_at: datetime) -> bool:
        return self.read_at is not None and self.read_at >= last_message_at

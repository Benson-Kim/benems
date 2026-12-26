from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import ClassVar, Self

from django.db import models
from django.db.models import Q

from apps.filestore.storage import Area, new_key

QUEUED = "queued"
PROCESSING = "processing"

LEASE = timedelta(minutes=10)
MAX_ATTEMPTS = 5
_FIRST_RETRY = timedelta(seconds=30)
_LONGEST_RETRY = timedelta(hours=1)
# How long a job may wait for a scanner or a store that is down before it is given up.
OUTAGE_PATIENCE = timedelta(hours=24)
OUTAGE_RETRY = timedelta(minutes=2)
# An attempt that lost its lease may still be writing, so its object is removed only after it must have ended.
_LATE_WRITE_MARGIN = timedelta(hours=1)


class DiscardedObject(models.Model):
    """A stored object that is no longer needed. It is recorded with the change that made it so, and deleted
    afterwards, so neither a crash nor a storage outage can leave a forgotten copy."""

    key = models.CharField(max_length=64, primary_key=True)
    delete_after = models.DateTimeField()
    # The record the file was added to, and the scope it was filed under, which can be a person's own. A legal
    # hold finds the files of a person by these.
    record_id = models.UUIDField(null=True, blank=True)
    scope_id = models.UUIDField(null=True, blank=True)
    # Set just before the store is asked, so a hold placed at that moment finds the file.
    swept_at = models.DateTimeField(null=True, blank=True)
    # The store has confirmed. Until then the next sweep asks again.
    removed = models.BooleanField(default=False)
    # A hold came after the removal, so the file has to be brought back.
    recall = models.BooleanField(default=False)
    # Until then only the worker that took the file may ask the store about it. A worker that stopped without a word
    # may have sent its request already, and one that arrives late would undo what another worker did in between.
    lease_until = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["delete_after"], condition=Q(removed=False, recall=False), name="filestore_discarded_due_idx"
            ),
            models.Index(fields=["swept_at"], condition=Q(removed=True), name="filestore_discarded_swept_idx"),
            models.Index(fields=["key"], condition=Q(recall=True), name="filestore_discarded_recall_idx"),
        ]

    def __str__(self) -> str:
        return self.key

    @staticmethod
    def unleased(now: datetime) -> Q:
        return Q(lease_until__isnull=True) | Q(lease_until__lte=now)

    @classmethod
    def add(
        cls, key: str, delete_after: datetime, *, record_id: uuid.UUID | None = None, scope_id: uuid.UUID | None = None
    ) -> None:
        if key:
            fresh = {"delete_after": delete_after, "swept_at": None, "removed": False, "recall": False}
            cls.objects.update_or_create(key=key, defaults={**fresh, "record_id": record_id, "scope_id": scope_id})


class LeasedJob(models.Model):
    """A row that is also a unit of background work.

    One worker holds it at a time through a lease that ends by itself. Attempts are counted when work starts,
    so a file that kills its worker is given up instead of being retried for ever.
    """

    OUTPUT_AREA: ClassVar[Area]
    GIVEN_UP: ClassVar[str] = "failed"

    status = models.CharField(max_length=24)
    attempts = models.PositiveSmallIntegerField(default=0)
    queued_at = models.DateTimeField(null=True, blank=True)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    # Since when something outside this job has kept it waiting.
    waiting_since = models.DateTimeField(null=True, blank=True)
    lease_token = models.UUIDField(null=True, blank=True)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    # Where the current attempt writes. The object counts only once the row says the work is done.
    output_key = models.CharField(max_length=64, blank=True)

    class Meta:
        abstract = True

    @classmethod
    def due(cls, now: datetime) -> Q:
        return Q(status=QUEUED, next_attempt_at__lte=now) | Q(status=PROCESSING, lease_expires_at__lte=now)

    @classmethod
    def claim(cls, now: datetime) -> Self | None:
        """Take the next due job, or None. Run in a short transaction of its own."""
        job = (
            cls._default_manager.select_for_update(skip_locked=True, of=("self",))
            .filter(cls.due(now))
            .order_by("next_attempt_at", "pk")
            .first()
        )
        if job is None:
            return None
        if job.attempts >= MAX_ATTEMPTS:
            job.give_up(now)
            return job
        job.let_go(job.output_key, now + _LATE_WRITE_MARGIN)
        job.status = PROCESSING
        job.attempts += 1
        job.lease_token = uuid.uuid4()
        job.lease_expires_at = now + LEASE
        job.output_key = new_key(cls.OUTPUT_AREA)
        job.save()
        return job

    def let_go(self, key: str, delete_after: datetime) -> None:
        """Have a stored object removed. A job whose files belong to a person says whose they are."""
        DiscardedObject.add(key, delete_after)

    def held(self) -> Self | None:
        """This job locked for its last step, or None when the lease passed to another worker."""
        return (
            type(self)
            ._default_manager.select_for_update(of=("self",))
            .filter(pk=self.pk, status=PROCESSING, lease_token=self.lease_token)
            .first()
        )

    def enqueue(self, now: datetime) -> None:
        self.status = QUEUED
        self.attempts = 0
        self.waiting_since = None
        self.queued_at = now
        self.next_attempt_at = now

    def end(self, status: str) -> None:
        self.status = status
        self.next_attempt_at = None
        self.lease_token = None
        self.lease_expires_at = None

    def retry(self, now: datetime) -> None:
        if self.attempts >= MAX_ATTEMPTS:
            self.give_up(now)
            return
        self.waiting_since = None
        self._wait(now, min(_FIRST_RETRY * 2**self.attempts, _LONGEST_RETRY))

    def postpone(self, now: datetime) -> None:
        """Wait for something outside this job, which is no reason to count the attempt against it."""
        self.waiting_since = self.waiting_since or now
        if now - self.waiting_since >= OUTAGE_PATIENCE:
            self.give_up(now)
            return
        self.attempts -= 1
        self._wait(now, OUTAGE_RETRY)

    def discard_output(self, now: datetime) -> None:
        """Let go of the object, after any worker still writing it must have stopped."""
        is_being_written = self.status == PROCESSING
        self.let_go(self.output_key, now + _LATE_WRITE_MARGIN if is_being_written else now)
        self.output_key = ""

    def give_up(self, now: datetime) -> None:
        self.discard_output(now)
        self.end(self.GIVEN_UP)
        self.on_given_up(now)
        self.save()

    def on_given_up(self, now: datetime) -> None:
        """Release whatever else the job holds."""

    def _wait(self, now: datetime, delay: timedelta) -> None:
        self.let_go(self.output_key, now)
        self.output_key = ""
        self.end(QUEUED)
        self.next_attempt_at = now + delay
        self.save()

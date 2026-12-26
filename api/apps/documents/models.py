from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import ClassVar

from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.documents.domain.kinds import FileKind, Refusal
from apps.documents.domain.purposes import Purpose
from apps.filestore.models import PROCESSING, QUEUED, DiscardedObject, LeasedJob
from apps.filestore.storage import Area, StoredObject, new_key
from apps.identity.domain.roles import SCOPE_CHOICES, ScopeType
from apps.identity.models import AppUser

UPLOAD_STALE_AFTER = timedelta(minutes=10)


class Document(LeasedJob):
    """A file someone added. The original waits in quarantine until the worker has checked and rebuilt it;
    only the rebuilt copy can ever be opened."""

    class Status(models.TextChoices):
        AWAITING_UPLOAD = "awaiting_upload", "Awaiting upload"
        UPLOADING = "uploading", "Uploading"
        QUEUED = QUEUED, "Waiting to be checked"
        PROCESSING = PROCESSING, "Being checked"
        AVAILABLE = "available", "Available"
        REJECTED = "rejected", "Rejected"
        FAILED = "failed", "Could not be checked"

    OUTPUT_AREA: ClassVar[Area] = Area.CLEAN

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    purpose = models.CharField(max_length=32, choices=[(p.value, p.value) for p in Purpose])
    # The record the file belongs to, in the app that owns that record.
    subject_type = models.CharField(max_length=32, blank=True)
    subject_id = models.UUIDField(null=True, blank=True)
    scope_type = models.CharField(max_length=32, choices=SCOPE_CHOICES)
    scope_id = models.UUIDField(null=True, blank=True)
    file_name = models.CharField(max_length=128)
    kind = models.CharField(max_length=8, blank=True, choices=[(k.value, k.value) for k in FileKind])
    refusal = models.CharField(max_length=32, blank=True, choices=[(r.value, r.value) for r in Refusal])
    quarantine_key = models.CharField(max_length=64, blank=True)
    original_sha256 = models.CharField(max_length=64, blank=True)
    original_size = models.PositiveIntegerField(null=True, blank=True)
    clean_size = models.PositiveIntegerField(null=True, blank=True)
    upload_token = models.UUIDField(null=True, blank=True)
    upload_started_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(AppUser, on_delete=models.PROTECT, related_name="documents_added")
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    available_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(scope_type=ScopeType.ORGANIZATION.value, scope_id__isnull=True)
                | (~Q(scope_type=ScopeType.ORGANIZATION.value) & Q(scope_id__isnull=False)),
                name="documents_document_scope_registered",
            ),
            models.CheckConstraint(
                condition=Q(subject_type="", subject_id__isnull=True)
                | (~Q(subject_type="") & Q(subject_id__isnull=False)),
                name="documents_document_subject_complete",
            ),
            # Only a finished check makes a file available, and then its rebuilt copy exists.
            models.CheckConstraint(
                condition=~Q(status="available")
                | (Q(available_at__isnull=False, clean_size__isnull=False) & ~Q(output_key="") & ~Q(kind="")),
                name="documents_document_available_is_checked",
            ),
            models.CheckConstraint(
                condition=(Q(status="rejected") & ~Q(refusal="")) | (~Q(status="rejected") & Q(refusal="")),
                name="documents_document_refusal_recorded",
            ),
            models.CheckConstraint(
                condition=Q(output_key="") | Q(output_key__startswith="clean/"), name="documents_document_output_area"
            ),
            models.CheckConstraint(
                condition=Q(quarantine_key="") | Q(quarantine_key__startswith="quarantine/"),
                name="documents_document_quarantine_area",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "next_attempt_at"], name="documents_queue_idx"),
            models.Index(fields=["scope_type", "scope_id", "created_at"], name="documents_scope_idx"),
            models.Index(fields=["subject_type", "subject_id"], name="documents_subject_idx"),
        ]

    def __str__(self) -> str:
        return f"Document {self.id} ({self.status})"

    def let_go(self, key: str, delete_after: datetime) -> None:
        DiscardedObject.add(key, delete_after, record_id=self.subject_id, scope_id=self.scope_id)

    def can_start_upload(self, now: datetime) -> bool:
        if self.status == self.Status.UPLOADING:
            return self.upload_started_at is None or self.upload_started_at <= now - UPLOAD_STALE_AFTER
        return self.status == self.Status.AWAITING_UPLOAD

    def start_upload(self, now: datetime) -> None:
        self.let_go(self.quarantine_key, now + UPLOAD_STALE_AFTER)
        self.status = self.Status.UPLOADING
        self.upload_token = uuid.uuid4()
        self.upload_started_at = now
        self.quarantine_key = new_key(Area.QUARANTINE)
        self.save()

    def abandon_upload(self, now: datetime) -> None:
        self.let_go(self.quarantine_key, now)
        self.quarantine_key = ""
        self.upload_token = None
        self.upload_started_at = None
        self.status = self.Status.AWAITING_UPLOAD
        self.save()

    def accept_upload(self, stored: StoredObject, now: datetime) -> None:
        self.original_sha256 = stored.sha256
        self.original_size = stored.size
        self.upload_token = None
        self.enqueue(now)
        self.save()

    def publish(self, kind: FileKind, stored: StoredObject, now: datetime) -> None:
        self._release_original(now)
        self.kind = kind.value
        self.clean_size = stored.size
        self.available_at = now
        self.end(self.Status.AVAILABLE)
        self.save()

    def reject(self, refusal: Refusal, now: datetime) -> None:
        self._release_original(now)
        self.let_go(self.output_key, now)
        self.output_key = ""
        self.refusal = refusal.value
        self.end(self.Status.REJECTED)
        self.save()

    def on_given_up(self, now: datetime) -> None:
        self._release_original(now)

    def discard_files(self, now: datetime) -> None:
        """Let go of every stored copy, before the row itself is deleted."""
        self.discard_output(now)
        # An upload may still be arriving at this key.
        is_arriving = self.status == self.Status.UPLOADING
        self.let_go(self.quarantine_key, now + 2 * UPLOAD_STALE_AFTER if is_arriving else now)
        self.quarantine_key = ""

    def _release_original(self, now: datetime) -> None:
        self.let_go(self.quarantine_key, now)
        self.quarantine_key = ""


class DownloadToken(models.Model):
    """Permission to fetch one document once, in one session, within a minute. Only its hash is stored."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    token_hash = models.CharField(max_length=64, unique=True)
    actor = models.ForeignKey(AppUser, on_delete=models.CASCADE, related_name="+")
    session_key_hash = models.CharField(max_length=64)
    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="download_tokens")
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(expires_at__gt=F("created_at"), expires_at__lte=F("created_at") + timedelta(seconds=60)),
                name="documents_token_short_lived",
            ),
        ]
        indexes = [models.Index(fields=["expires_at"], name="documents_token_expiry_idx")]

    def __str__(self) -> str:
        return f"Download token {self.id}"

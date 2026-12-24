from __future__ import annotations

import uuid
from datetime import datetime

from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.identity.models import AppUser


class ImportBatch(models.Model):
    """Rows waiting to be applied together. Someone other than the uploader applies them."""

    class Status(models.TextChoices):
        STAGED = "staged", "Staged"
        PREVIEWED = "previewed", "Previewed"
        COMMITTED = "committed", "Committed"
        DISCARDED = "discarded", "Discarded"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=32)
    source = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.STAGED)
    row_count = models.PositiveIntegerField(default=0)
    # Covers every row, what will happen to it and the current state of its target.
    preview_digest = models.CharField(max_length=64, blank=True)
    uploaded_by = models.ForeignKey(AppUser, on_delete=models.PROTECT, related_name="imports_uploaded")
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    previewed_at = models.DateTimeField(null=True, blank=True)
    committed_by = models.ForeignKey(
        AppUser, on_delete=models.PROTECT, null=True, blank=True, related_name="imports_committed"
    )
    closed_at = models.DateTimeField(null=True, blank=True)
    cleared_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(committed_by__isnull=True) | ~Q(committed_by=F("uploaded_by")),
                name="imports_batch_two_people",
            ),
            models.CheckConstraint(
                condition=~Q(status="committed") | Q(committed_by__isnull=False, closed_at__isnull=False),
                name="imports_batch_commit_recorded",
            ),
            models.CheckConstraint(
                condition=~Q(status__in=["previewed", "committed"]) | ~Q(preview_digest=""),
                name="imports_batch_previewed_first",
            ),
        ]
        indexes = [models.Index(fields=["-created_at", "-id"], name="imports_batch_newest")]

    def __str__(self) -> str:
        return f"Import {self.id} ({self.kind}, {self.status})"

    def is_open(self) -> bool:
        return self.status in (self.Status.STAGED, self.Status.PREVIEWED)

    def rows_added(self, count: int) -> None:
        """New rows make any earlier preview out of date."""
        self.row_count += count
        self.status = self.Status.STAGED
        self.preview_digest = ""
        self.previewed_at = None
        self.save(update_fields=["row_count", "status", "preview_digest", "previewed_at"])

    def previewed(self, digest: str, now: datetime) -> None:
        self.status = self.Status.PREVIEWED
        self.preview_digest = digest
        self.previewed_at = now
        self.save(update_fields=["status", "preview_digest", "previewed_at"])


class ImportRow(models.Model):
    class Action(models.TextChoices):
        PENDING = "pending", "Pending"
        CREATE = "create", "Create"
        UPDATE = "update", "Update"
        LINK = "link", "Link to an existing record"
        UNCHANGED = "unchanged", "Unchanged"
        INVALID = "invalid", "Invalid"

    batch = models.ForeignKey(ImportBatch, on_delete=models.PROTECT, related_name="rows")
    row_number = models.PositiveIntegerField()
    source_key = models.CharField(max_length=128, blank=True)
    # Finds the rows of a person already known under this key, even rows no preview could match.
    key_digest = models.CharField(max_length=64, blank=True)
    # Cleaned values only; the text as uploaded is never stored.
    values = models.JSONField(default=dict, blank=True)
    cleaned_fields = models.JSONField(default=list, blank=True)
    errors = models.JSONField(default=list, blank=True)
    action = models.CharField(max_length=16, choices=Action.choices, default=Action.PENDING)
    target_id = models.UUIDField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["batch", "row_number"], name="imports_row_unique_number")]
        indexes = [
            models.Index(fields=["target_id"], name="imports_row_target"),
            models.Index(fields=["key_digest"], name="imports_row_key"),
        ]

    def __str__(self) -> str:
        return f"Row {self.row_number} of {self.batch_id}"


class SourceIdentity(models.Model):
    """Which record a source's own key became, so running an import again never creates it twice.
    Outlives the record's erasure, so an erased person cannot come back through an old file."""

    kind = models.CharField(max_length=32)
    source = models.CharField(max_length=64)
    key_digest = models.CharField(max_length=64)
    target_id = models.UUIDField()
    # Null for one a restore brought back, whose import may be newer than the backup.
    batch = models.ForeignKey(ImportBatch, on_delete=models.PROTECT, null=True, blank=True, related_name="identities")
    erased = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        verbose_name_plural = "source identities"
        constraints = [
            models.UniqueConstraint(fields=["kind", "source", "key_digest"], name="imports_identity_unique_key"),
        ]
        indexes = [models.Index(fields=["target_id"], name="imports_identity_target")]

    def __str__(self) -> str:
        return f"{self.kind} from {self.source}: {self.target_id}"

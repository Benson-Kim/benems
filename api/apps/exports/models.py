from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from enum import StrEnum
from typing import ClassVar

from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.exports.domain.datasets import Sensitivity
from apps.exports.domain.release import UNAPPROVED_LIMIT
from apps.filestore.models import PROCESSING, QUEUED, LeasedJob
from apps.filestore.storage import Area, StoredObject
from apps.identity.domain.roles import SCOPE_CHOICES
from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError, PermissionDeniedError

APPROVAL_WINDOW = timedelta(hours=72)
FILE_LIFETIME = timedelta(hours=24)


class ExportFormat(StrEnum):
    CSV = "csv"
    JSON = "json"
    PDF = "pdf"


class Export(LeasedJob):
    """A request to take data out. Its rows are fixed when it is made, so what is approved, counted and
    downloaded is one and the same."""

    class Status(models.TextChoices):
        AWAITING_APPROVAL = "awaiting_approval", "Awaiting approval"
        QUEUED = QUEUED, "Waiting to be written"
        PROCESSING = PROCESSING, "Being written"
        READY = "ready", "Ready"
        DECLINED = "declined", "Declined"
        FAILED = "failed", "Failed"
        EXPIRED = "expired", "Expired"

    OUTPUT_AREA: ClassVar[Area] = Area.EXPORTS

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dataset = models.CharField(max_length=64)
    dataset_label = models.CharField(max_length=128)
    # The chosen columns as {"key", "label"}, in order.
    columns = models.JSONField()
    format = models.CharField(max_length=8, choices=[(f.value, f.value) for f in ExportFormat])
    purpose = models.TextField()
    sensitivity = models.CharField(max_length=16, choices=[(s.value, s.value) for s in Sensitivity])
    row_count = models.PositiveIntegerField()
    personal_records = models.PositiveIntegerField()
    approval_required = models.BooleanField()
    requested_by = models.ForeignKey(AppUser, on_delete=models.PROTECT, related_name="exports_requested")
    approved_by = models.ForeignKey(
        AppUser, on_delete=models.PROTECT, null=True, blank=True, related_name="exports_approved"
    )
    declined_by = models.ForeignKey(
        AppUser, on_delete=models.PROTECT, null=True, blank=True, related_name="exports_declined"
    )
    decision_note = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    decided_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField()
    file_size = models.PositiveIntegerField(null=True, blank=True)
    download_count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(Q(approved_by__isnull=True) | ~Q(approved_by=F("requested_by")))
                & (Q(declined_by__isnull=True) | ~Q(declined_by=F("requested_by"))),
                name="exports_export_no_self_decision",
            ),
            models.CheckConstraint(
                condition=Q(approval_required=True)
                | Q(personal_records__lte=UNAPPROVED_LIMIT, sensitivity__in=["none", "personal"]),
                name="exports_export_large_or_sensitive_needs_approval",
            ),
            models.CheckConstraint(
                condition=Q(approval_required=False)
                | Q(approved_by__isnull=False)
                | ~Q(status__in=["queued", "processing", "ready"]),
                name="exports_export_not_written_before_approval",
            ),
            models.CheckConstraint(
                condition=~Q(status="ready") | (~Q(output_key="") & Q(file_size__isnull=False)),
                name="exports_export_ready_has_a_file",
            ),
            models.CheckConstraint(
                condition=Q(sensitivity__in=[s.value for s in Sensitivity]), name="exports_export_known_sensitivity"
            ),
            models.CheckConstraint(
                condition=Q(output_key="") | Q(output_key__startswith="exports/"), name="exports_export_output_area"
            ),
        ]
        indexes = [
            models.Index(fields=["status", "next_attempt_at"], name="exports_queue_idx"),
            models.Index(fields=["requested_by", "created_at"], name="exports_requester_idx"),
            models.Index(fields=["status", "expires_at"], name="exports_expiry_idx"),
        ]

    def __str__(self) -> str:
        return f"Export {self.id} ({self.status})"

    def status_at(self, now: datetime) -> str:
        if self.status in (self.Status.AWAITING_APPROVAL, self.Status.READY) and self.expires_at <= now:
            return self.Status.EXPIRED.value
        return self.status

    def _decide(self, decider: AppUser, note: str, now: datetime) -> None:
        if decider.pk == self.requested_by_id:
            raise PermissionDeniedError(
                "You cannot decide your own export.", details={"policy_id": "pol.no-self-decision"}
            )
        if self.status_at(now) != self.Status.AWAITING_APPROVAL:
            raise ConflictError("This export is no longer waiting for a decision.")
        self.decision_note = note
        self.decided_at = now

    def approve(self, approver: AppUser, note: str, now: datetime) -> None:
        self._decide(approver, note, now)
        self.approved_by = approver
        self.expires_at = now + FILE_LIFETIME
        self.enqueue(now)
        self.save()

    def decline(self, decider: AppUser, note: str, now: datetime) -> None:
        self._decide(decider, note, now)
        self.declined_by = decider
        self.end(self.Status.DECLINED)
        self._forget_rows()
        self.save()

    def complete(self, stored: StoredObject, now: datetime) -> None:
        self.file_size = stored.size
        self.expires_at = now + FILE_LIFETIME
        self.end(self.Status.READY)
        self._forget_rows()
        self.save()

    def expire(self, now: datetime) -> None:
        self.discard_output(now)
        self.end(self.Status.EXPIRED)
        self._forget_rows()
        self.save()

    def on_given_up(self, now: datetime) -> None:
        self._forget_rows()

    def _forget_rows(self) -> None:
        """The frozen rows are personal data and serve no purpose once the file exists or never will."""
        ExportRows.objects.filter(export=self).delete()


class ExportScope(models.Model):
    """An event, school or retreat that appears in an export. Access to every one of them is checked again
    at approval and at each download."""

    export = models.ForeignKey(Export, on_delete=models.CASCADE, related_name="scopes")
    scope_type = models.CharField(max_length=32, choices=SCOPE_CHOICES)
    scope_id = models.UUIDField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["export", "scope_type", "scope_id"], nulls_distinct=False, name="exports_scope_once"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.scope_type}:{self.scope_id or '-'}"


class ExportRows(models.Model):
    """The frozen rows, kept only until the file is written."""

    export = models.OneToOneField(Export, on_delete=models.CASCADE, primary_key=True, related_name="frozen")
    rows = models.JSONField()

    def __str__(self) -> str:
        return f"Rows of export {self.export_id}"

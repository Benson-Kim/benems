from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError, PermissionDeniedError

DRAFT_LIFETIME = timedelta(days=7)


class PublicationSnapshot(models.Model):
    """Public figures as of one moment. Hidden values are never stored, so nothing here can reveal them."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        DISCARDED = "discarded", "Discarded"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source = models.CharField(max_length=64)
    title = models.CharField(max_length=128)
    coverage = models.TextField()
    definition_version = models.CharField(max_length=32)
    figures = models.JSONField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    # The newest published snapshot these figures were compared with; 0 when there was none.
    compared_up_to = models.PositiveIntegerField()
    sequence = models.PositiveIntegerField(null=True, blank=True, unique=True)
    prepared_by = models.ForeignKey(AppUser, on_delete=models.PROTECT, related_name="publications_prepared")
    prepared_at = models.DateTimeField(default=timezone.now, editable=False)
    published_by = models.ForeignKey(
        AppUser, on_delete=models.PROTECT, null=True, blank=True, related_name="publications_published"
    )
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(published_by__isnull=True) | ~Q(published_by=F("prepared_by")),
                name="publications_snapshot_second_person",
            ),
            models.CheckConstraint(
                condition=Q(
                    status="published",
                    sequence__isnull=False,
                    published_by__isnull=False,
                    published_at__isnull=False,
                )
                | Q(status__in=["draft", "discarded"], sequence__isnull=True, published_by__isnull=True),
                name="publications_snapshot_published_complete",
            ),
            models.CheckConstraint(
                condition=Q(sequence__isnull=True) | Q(sequence=F("compared_up_to") + 1),
                name="publications_snapshot_compared_with_all",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "prepared_at"], name="publications_status_idx"),
            models.Index(fields=["source", "sequence"], name="publications_source_idx"),
        ]

    def __str__(self) -> str:
        return f"Public figures {self.id} ({self.status})"

    def has_lapsed(self, now: datetime) -> bool:
        return self.status == self.Status.DRAFT and self.prepared_at + DRAFT_LIFETIME <= now

    def publish(self, publisher: AppUser, latest: int, joins_digest: str, now: datetime) -> None:
        if publisher.pk == self.prepared_by_id:
            raise PermissionDeniedError(
                "Someone else must publish figures you prepared.", details={"policy_id": "pol.no-self-decision"}
            )
        self._require_draft(now)
        if self.compared_up_to != latest:
            raise ConflictError("Other figures were published after these were prepared. Prepare them again.")
        self.cohort.require_same_joins(joins_digest)
        self.status = self.Status.PUBLISHED
        self.sequence = latest + 1
        self.published_by = publisher
        self.published_at = now
        self.save()

    def discard(self, now: datetime) -> None:
        self._require_draft(now)
        self.lapse()

    def lapse(self) -> None:
        self.status = self.Status.DISCARDED
        self.save()

    def _require_draft(self, now: datetime) -> None:
        if self.status != self.Status.DRAFT or self.has_lapsed(now):
            raise ConflictError("These figures are no longer a draft.")


class CountedPeople(models.Model):
    """Who was counted, as keyed hashes, each with the positions of the shown figures that counted them.
    Later figures are compared with it, so it stays even when a draft is discarded: its figures were read."""

    members = models.JSONField()
    # Which records counted as one person when the figures were compared. Empty when nobody noted it.
    joins_digest = models.CharField(max_length=64, blank=True, default="", editable=False)

    class Meta:
        abstract = True

    def require_same_joins(self, joins_digest: str) -> None:
        """Any join counts, also one of people these figures leave out: it can change what an earlier set tells
        about them."""
        if not self.joins_digest:
            raise ConflictError("These figures can no longer be published. Prepare them again.")
        if self.joins_digest != joins_digest:
            raise ConflictError(
                "Two records of one person were joined since these figures were prepared. Prepare them again."
            )


class SnapshotCohort(CountedPeople):
    snapshot = models.OneToOneField(
        PublicationSnapshot, on_delete=models.PROTECT, primary_key=True, related_name="cohort"
    )

    def __str__(self) -> str:
        return f"People counted in {self.snapshot_id}"


class MembershipKey(models.Model):
    """The one key behind those hashes, itself encrypted. Losing it makes earlier figures incomparable."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    sealed_key = models.TextField()
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(id=1), name="publications_one_membership_key")]

    def __str__(self) -> str:
        return "Membership key"

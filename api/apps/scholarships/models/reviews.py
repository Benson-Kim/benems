from __future__ import annotations

import uuid
from datetime import datetime

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.identity.models import AppUser
from apps.scholarships.domain.enums import ApplicationState, AssignmentState, Recommendation
from apps.scholarships.models._checks import choices, filled, one_of, sealed
from apps.scholarships.models.applications import ScholarshipApplication


class ScholarshipConflict(models.Model):
    """A person's declared conflict of interest with one application. It is never withdrawn."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.ForeignKey(ScholarshipApplication, on_delete=models.PROTECT, related_name="conflicts")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="scholarship_conflicts")
    declared_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reason = models.TextField()
    declared_at = models.DateTimeField(default=timezone.now, editable=False)
    # How the case stood right after. It closes to the person who declared the conflict, so later news of it
    # must not reach them, not even in the answer to a retry.
    application_state = models.CharField(max_length=24, choices=choices(ApplicationState))
    application_version = models.PositiveIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["application", "user"], name="scholarships_conflict_once"),
            models.CheckConstraint(condition=sealed("reason"), name="scholarships_conflict_text_sealed"),
        ]

    def __str__(self) -> str:
        return f"Conflict {self.id}"


class ReviewAssignment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.ForeignKey(ScholarshipApplication, on_delete=models.PROTECT, related_name="assignments")
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="scholarship_assignments"
    )
    state = models.CharField(max_length=24, choices=choices(AssignmentState), default=AssignmentState.ASSIGNED.value)
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    assigned_at = models.DateTimeField(default=timezone.now)
    conflict_declared_at = models.DateTimeField(null=True, blank=True)
    conflict_reason = models.TextField(blank=True)
    removed_at = models.DateTimeField(null=True, blank=True)
    removed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    removal_reason = models.TextField(blank=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["application", "reviewer"], name="scholarships_assignment_once"),
            models.UniqueConstraint(fields=["id", "application", "reviewer"], name="scholarships_assignment_key"),
            models.CheckConstraint(
                condition=one_of("state", AssignmentState), name="scholarships_assignment_known_state"
            ),
            models.CheckConstraint(
                condition=(
                    Q(state=AssignmentState.CONFLICT_DECLARED.value, conflict_declared_at__isnull=False)
                    & filled("conflict_reason")
                )
                | (
                    ~Q(state=AssignmentState.CONFLICT_DECLARED.value)
                    & Q(conflict_declared_at__isnull=True, conflict_reason="")
                ),
                name="scholarships_assignment_conflict_recorded",
            ),
            models.CheckConstraint(
                condition=~Q(state=AssignmentState.REMOVED.value)
                | (Q(removed_at__isnull=False, removed_by__isnull=False) & filled("removal_reason")),
                name="scholarships_assignment_removal_recorded",
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="scholarships_assignment_version_positive"),
            models.CheckConstraint(
                condition=sealed("conflict_reason", "removal_reason"), name="scholarships_assignment_text_sealed"
            ),
        ]
        indexes = [models.Index(fields=["reviewer", "state"], name="scholarships_assign_reviewer")]

    def __str__(self) -> str:
        return f"Assignment {self.id} ({self.state})"

    def return_to_review(self, by: AppUser, now: datetime) -> None:
        self.state = AssignmentState.ASSIGNED.value
        self.assigned_by, self.assigned_at = by, now
        self.removed_by, self.removed_at, self.removal_reason = None, None, ""
        self.version += 1

    def remove(self, by: AppUser, reason: str, now: datetime) -> None:
        self.state = AssignmentState.REMOVED.value
        self.removed_by, self.removed_at, self.removal_reason = by, now, reason
        self.version += 1

    def recuse(self, reason: str, now: datetime) -> None:
        self.state = AssignmentState.CONFLICT_DECLARED.value
        self.conflict_declared_at, self.conflict_reason = now, reason
        self.version += 1


class ScholarshipReview(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    assignment = models.ForeignKey(ReviewAssignment, on_delete=models.PROTECT, related_name="reviews")
    application = models.ForeignKey(ScholarshipApplication, on_delete=models.PROTECT, related_name="reviews")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    revision_number = models.PositiveIntegerField()
    recommendation = models.CharField(max_length=16, choices=choices(Recommendation))
    rationale = models.TextField()
    supersedes = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="superseded_by"
    )
    submitted_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["assignment", "revision_number"], name="scholarships_review_once"),
            models.UniqueConstraint(
                fields=["supersedes"],
                condition=Q(supersedes__isnull=False),
                name="scholarships_review_superseded_once",
            ),
            models.UniqueConstraint(fields=["assignment", "id"], name="scholarships_review_assignment_key"),
            models.UniqueConstraint(fields=["application", "id"], name="scholarships_review_application_key"),
            models.CheckConstraint(
                condition=Q(supersedes__isnull=True) | ~Q(supersedes=F("id")),
                name="scholarships_review_not_own_successor",
            ),
            models.CheckConstraint(
                condition=one_of("recommendation", Recommendation) & Q(revision_number__gte=1),
                name="scholarships_review_known_values",
            ),
            models.CheckConstraint(condition=sealed("rationale"), name="scholarships_review_text_sealed"),
        ]

    def __str__(self) -> str:
        return f"Review {self.id}"

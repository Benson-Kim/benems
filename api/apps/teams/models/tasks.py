from __future__ import annotations

import uuid
from datetime import datetime

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.teams.domain.enums import TaskChangeKind, TaskState
from apps.teams.domain.rules import MAX_TITLE
from apps.teams.models._checks import ARCHIVE_EXPLAINED, choices, one_of, scope_kind_matches, trimmed
from apps.teams.models.members import TeamMember


class Task(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=MAX_TITLE)
    description = models.TextField(blank=True, default="")
    owner = models.ForeignKey(TeamMember, on_delete=models.PROTECT, related_name="owned_tasks")
    event_scope_id = models.UUIDField(null=True, blank=True)
    # Null without an id, so the composite key to the registry skips the row.
    event_scope_kind = models.CharField(  # noqa: DJ001
        max_length=32, choices=[(ScopeType.EVENT.value, "Event")], null=True, blank=True
    )
    session_scope_id = models.UUIDField(null=True, blank=True)
    session_scope_kind = models.CharField(  # noqa: DJ001
        max_length=32, choices=[(ScopeType.RETREAT_SESSION.value, "Retreat session")], null=True, blank=True
    )
    graduate_id = models.UUIDField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)
    required_for_event = models.BooleanField(default=False)
    state = models.CharField(max_length=16, choices=choices(TaskState), default=TaskState.TODO.value)
    completed_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    archived_at = models.DateTimeField(null=True, blank=True)
    archive_reason = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=trimmed("title"), name="teams_task_title_present_and_trimmed"),
            models.CheckConstraint(condition=one_of("state", TaskState), name="teams_task_known_state"),
            models.CheckConstraint(
                condition=Q(state=TaskState.DONE.value, completed_at__isnull=False)
                | (~Q(state=TaskState.DONE.value) & Q(completed_at__isnull=True)),
                name="teams_task_done_when_completed",
            ),
            models.CheckConstraint(
                condition=scope_kind_matches("event_scope", ScopeType.EVENT.value), name="teams_task_event_kind"
            ),
            models.CheckConstraint(
                condition=scope_kind_matches("session_scope", ScopeType.RETREAT_SESSION.value),
                name="teams_task_session_kind",
            ),
            models.CheckConstraint(
                condition=Q(session_scope_id__isnull=True) | Q(event_scope_id__isnull=False),
                name="teams_task_session_has_an_event",
            ),
            models.CheckConstraint(
                condition=Q(required_for_event=False) | Q(event_scope_id__isnull=False),
                name="teams_task_required_for_an_event",
            ),
            models.CheckConstraint(condition=ARCHIVE_EXPLAINED, name="teams_task_archive_explained"),
            models.CheckConstraint(condition=Q(version__gte=1), name="teams_task_version_positive"),
        ]
        indexes = [
            models.Index(fields=["-created_at", "-id"], name="teams_task_newest_idx"),
            models.Index(fields=["event_scope_id"], name="teams_task_event_idx"),
            models.Index(fields=["session_scope_id"], name="teams_task_session_idx"),
        ]

    def __str__(self) -> str:
        return str(self.pk)

    def place(self, event_id: uuid.UUID | None, session_id: uuid.UUID | None) -> None:
        self.event_scope_id = event_id
        self.event_scope_kind = ScopeType.EVENT.value if event_id else None
        self.session_scope_id = session_id
        self.session_scope_kind = ScopeType.RETREAT_SESSION.value if session_id else None

    def move_to(self, state: TaskState, by: AppUser, now: datetime) -> None:
        self.state = state.value
        self.completed_at = now if state == TaskState.DONE else None
        self.touch(by, now)

    def archive(self, reason: str, by: AppUser, now: datetime) -> None:
        self.archived_at = now
        self.archive_reason = reason
        self.touch(by, now)

    def restore(self, by: AppUser, now: datetime) -> None:
        self.archived_at = None
        self.archive_reason = ""
        self.touch(by, now)

    def touch(self, by: AppUser, now: datetime) -> None:
        self.version += 1
        self.updated_by = by
        self.updated_at = now


class TaskCollaborator(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task = models.ForeignKey(Task, on_delete=models.PROTECT, related_name="collaborations")
    member = models.ForeignKey(TeamMember, on_delete=models.PROTECT, related_name="collaborations")
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    added_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["task", "member"], name="teams_collaborator_once")]

    def __str__(self) -> str:
        return f"{self.task_id}:{self.member_id}"


class TaskChange(models.Model):
    """One step in a task's history. ``occurred_at`` equals the task's ``updated_at`` of the same change, which is
    how the database matches the two."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task = models.ForeignKey(Task, on_delete=models.PROTECT, related_name="changes")
    kind = models.CharField(max_length=16, choices=choices(TaskChangeKind))
    actor_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    # A task state, or the id of the member who owned the task.
    from_value = models.CharField(max_length=64, blank=True, default="")
    to_value = models.CharField(max_length=64)
    reason = models.TextField(blank=True, default="")
    occurred_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [models.CheckConstraint(condition=one_of("kind", TaskChangeKind), name="teams_change_known_kind")]
        indexes = [models.Index(fields=["task", "occurred_at", "id"], name="teams_change_history_idx")]

    def __str__(self) -> str:
        return f"{self.kind}:{self.task_id}"

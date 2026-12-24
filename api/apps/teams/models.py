from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.identity.domain.roles import ScopeType
from apps.identity.models import ScopeNode
from apps.platform.records import ArchivableRecord, VersionedRecord
from apps.teams.domain.tasks import MAX_TEXT, MAX_TITLE, TaskState


class TeamMember(ArchivableRecord):
    """A person's profile on the team. The sign-in account is separate: this row only points at it."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="team_member"
    )
    name = models.CharField(max_length=128)
    active_until = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=~Q(name=""), name="teams_member_name_present")]
        indexes = [models.Index(fields=["name", "id"], name="teams_member_name_idx")]

    def __str__(self) -> str:
        return self.name


class Task(VersionedRecord):
    """Work owned by the organization (no scope) or by one registered event."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=MAX_TITLE)
    description = models.CharField(max_length=MAX_TEXT, blank=True)
    owner = models.ForeignKey(TeamMember, on_delete=models.PROTECT, related_name="tasks_owned")
    collaborators: models.ManyToManyField[TeamMember, TaskCollaborator] = models.ManyToManyField(
        TeamMember, through="TaskCollaborator", related_name="tasks_joined"
    )
    event = models.ForeignKey(ScopeNode, on_delete=models.PROTECT, null=True, blank=True, related_name="tasks")
    # EVENT with an event and NULL without: a composite key on (event_id, event_kind) then refuses other kinds.
    event_kind = models.CharField(max_length=32, null=True, blank=True)  # noqa: DJ001
    due = models.DateField(null=True, blank=True)
    required_for_event = models.BooleanField(default=False)
    state = models.CharField(
        max_length=16, choices=[(s.value, s.value) for s in TaskState], default=TaskState.TODO.value
    )
    # Why the latest move was made; the database copies it into the task's history.
    state_reason = models.CharField(max_length=MAX_TEXT, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(event__isnull=True, event_kind__isnull=True)
                | Q(event__isnull=False, event_kind__isnull=False, event_kind=ScopeType.EVENT.value),
                name="teams_task_belongs_to_event_or_organization",
            ),
            models.CheckConstraint(
                condition=Q(required_for_event=False) | Q(event__isnull=False), name="teams_task_required_needs_event"
            ),
            models.CheckConstraint(
                condition=Q(state__in=sorted(s.value for s in TaskState)), name="teams_task_known_state"
            ),
            models.CheckConstraint(
                condition=Q(state=TaskState.DONE.value, completed_at__isnull=False)
                | (~Q(state=TaskState.DONE.value) & Q(completed_at__isnull=True)),
                name="teams_task_completed_at_when_done",
            ),
        ]
        indexes = [
            models.Index(fields=["event", "created_at", "id"], name="teams_task_event_idx"),
            models.Index(fields=["created_at", "id"], name="teams_task_created_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.title} ({self.state})"


class TaskCollaborator(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="collaborations")
    member = models.ForeignKey(TeamMember, on_delete=models.PROTECT, related_name="collaborations")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["task", "member"], name="teams_collaborator_unique")]

    def __str__(self) -> str:
        return f"{self.member_id} on {self.task_id}"


class TaskChange(models.Model):
    """Append-only history of a task. A trigger on the task writes it, and nothing else can."""

    class Kind(models.TextChoices):
        CREATED = "CREATED", "Created"
        ASSIGNED = "ASSIGNED", "Assigned"
        TRANSITION = "TRANSITION", "Transition"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task = models.ForeignKey(Task, on_delete=models.PROTECT, related_name="history")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    from_value = models.CharField(max_length=64, blank=True)
    to_value = models.CharField(max_length=64)
    reason = models.CharField(max_length=MAX_TEXT, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        indexes = [models.Index(fields=["task", "created_at"], name="teams_change_task_idx")]

    def __str__(self) -> str:
        return f"{self.kind} {self.from_value}->{self.to_value}"

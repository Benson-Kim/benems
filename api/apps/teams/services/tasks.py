"""Changes to tasks of the organization and of single events. The database writes each task's history."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from django.utils import timezone

from apps.identity.domain.policy import Action, AuthorizationContext
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser, ScopeNode
from apps.identity.services.authorization import acting_role, authorize, load_actor
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.http.etag import IfMatch
from apps.platform.records import apply_changes
from apps.platform.services.acting import elevated, event_scope, hold_accounts, record_success
from apps.platform.services.audit import record_audit_event
from apps.teams.domain.tasks import CLOSED_STATES, TaskCommand, TaskState, may_move_task, next_state
from apps.teams.models import Task, TaskCollaborator
from apps.teams.selectors.members import current_members
from apps.teams.selectors.tasks import get_task, is_participant

# Recorded when someone moves a task because they are on it, whatever their role.
PARTICIPANT_POLICY = "pol.task.participant.v1"


@dataclass(frozen=True, slots=True)
class TaskDraft:
    title: str
    owner_id: uuid.UUID
    description: str = ""
    collaborator_ids: tuple[uuid.UUID, ...] = field(default_factory=tuple)
    event_id: uuid.UUID | None = None
    due: date | None = None
    required_for_event: bool = False


def _locked(user: AppUser, task_id: uuid.UUID, now: datetime) -> Task:
    get_task(user, task_id, now)
    hold_accounts(user)
    task = Task.objects.select_for_update(no_key=True, of=("self",)).filter(pk=task_id).first()
    if task is None:
        raise NotFoundError()
    return task


def _assert_event(user: AppUser, event_id: uuid.UUID | None) -> None:
    if event_id is None:
        return
    with elevated(user):
        registered = ScopeNode.objects.filter(pk=event_id, kind=ScopeType.EVENT.value).exists()
    if not registered:
        raise ValidationError("Choose an event that still exists.")


def _assert_consistent(owner_id: uuid.UUID, collaborators: Iterable[uuid.UUID], task: Task) -> None:
    if owner_id in set(collaborators):
        raise ValidationError("The owner is already on the task; choose other members as collaborators.")
    if task.required_for_event and task.event_id is None:
        raise ValidationError("Link an event before marking the task as required for it.")


def create_task(user: AppUser, draft: TaskDraft, now: datetime | None = None) -> Task:
    now = now or timezone.now()
    decision = authorize(
        user, Action.TEAM_MANAGE, AuthorizationContext(now=now, required_scope=event_scope(draft.event_id))
    )
    _assert_event(user, draft.event_id)
    collaborators = set(draft.collaborator_ids)
    task = Task(
        title=draft.title,
        description=draft.description,
        owner_id=draft.owner_id,
        event_id=draft.event_id,
        event_kind=ScopeType.EVENT.value if draft.event_id else None,
        due=draft.due,
        required_for_event=draft.required_for_event,
        created_at=now,
        updated_at=now,
    )
    _assert_consistent(draft.owner_id, collaborators, task)
    current_members({draft.owner_id, *collaborators}, now)
    hold_accounts(user)
    task.save(force_insert=True)
    TaskCollaborator.objects.bulk_create(TaskCollaborator(task=task, member_id=pk) for pk in sorted(collaborators))
    record_success(user, decision, "team.task.create", "task", task.pk)
    return task


def update_task(
    user: AppUser, task_id: uuid.UUID, changes: Mapping[str, Any], if_match: IfMatch, now: datetime | None = None
) -> Task:
    """Edit a task. Moving it to another event needs authority over both."""
    now = now or timezone.now()
    task = _locked(user, task_id, now)
    decision = authorize(
        user, Action.TEAM_MANAGE, AuthorizationContext(now=now, required_scope=event_scope(task.event_id))
    )
    if_match.check(task.version)
    changed = ["event", "event_kind", "owner"]
    event_id = changes.get("event_id", task.event_id)
    if event_id != task.event_id:
        authorize(user, Action.TEAM_MANAGE, AuthorizationContext(now=now, required_scope=event_scope(event_id)))
        _assert_event(user, event_id)
        task.event_id = event_id
        task.event_kind = ScopeType.EVENT.value if event_id else None
    if TaskState(task.state) in CLOSED_STATES:
        raise ConflictError("Reopen this task before editing it.")
    changed += apply_changes(task, changes, ("title", "description", "due", "required_for_event"))
    before = set(task.collaborations.values_list("member_id", flat=True))
    after = set(changes["collaborator_ids"]) if "collaborator_ids" in changes else before
    former_owner, owner_id = task.owner_id, changes.get("owner_id", task.owner_id)
    _assert_consistent(owner_id, after, task)
    # People already on the task may have left the team since; only newcomers must be current.
    current_members(({owner_id} | after) - before - {former_owner}, now)
    task.owner_id = owner_id
    task.save_revision(changed, now)
    task.collaborations.filter(member_id__in=before - after).delete()
    TaskCollaborator.objects.bulk_create(TaskCollaborator(task=task, member_id=pk) for pk in sorted(after - before))
    record_success(user, decision, "team.task.update", "task", task.pk)
    return task


def move_task(
    user: AppUser,
    task_id: uuid.UUID,
    command: TaskCommand,
    reason: str,
    if_match: IfMatch,
    now: datetime | None = None,
) -> Task:
    """Move a task along. Its owner and collaborators may, and so may whoever manages its scope."""
    now = now or timezone.now()
    task = _locked(user, task_id, now)
    actor = load_actor(user)
    scope = event_scope(task.event_id)
    participant = is_participant(user, task, now)
    policy_id = PARTICIPANT_POLICY
    if participant:
        role = next((g.role.value for g in actor.grants if g.is_live(now) and g.covers(scope, ())), None)
        if role is None:
            raise PermissionDeniedError("You no longer have access to this task's event.")
    else:
        decision = authorize(user, Action.TEAM_MANAGE, AuthorizationContext(now=now, required_scope=scope))
        role, policy_id = acting_role(decision), decision.policy_id
    if not may_move_task(is_participant=participant, manages_scope=not participant):
        raise PermissionDeniedError("Only the people on this task can move it.")
    if_match.check(task.version)
    reason = reason.strip()
    before = TaskState(task.state)
    after = next_state(before, command, reason)
    task.state, task.state_reason = after.value, reason
    task.completed_at = now if after == TaskState.DONE else None
    task.save_revision(["state", "state_reason", "completed_at"], now)
    record_audit_event(
        action="team.task.move",
        resource_type="task",
        resource_id=str(task.pk),
        outcome="success",
        actor_id=user.pk,
        actor_role=role,
        policy_id=policy_id,
        metadata={"to": after.value},
    )
    return task

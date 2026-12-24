"""Tasks a person may read."""

from __future__ import annotations

import uuid
from datetime import datetime

from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.identity.domain.policy import RULES, Action, AuthorizationContext
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.identity.services.authorization import authorize, load_actor
from apps.platform.domain.errors import NotFoundError
from apps.platform.services.acting import Coverage, coverage_of
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.teams.domain.tasks import TaskState
from apps.teams.models import Task, TaskChange, TaskCollaborator, TeamMember
from apps.teams.selectors.members import is_current

TASKS = Keyset("tasks", ("-created_at", "id"))
HISTORY = Keyset("task-history", ("created_at", "id"))
EVERY_ROLE = frozenset(Role)


def _covered(coverage: Coverage) -> Q:
    return Q() if coverage.everything else Q(event_id__in=coverage.events)


def _own_profile(user: AppUser, now: datetime) -> TeamMember | None:
    """The person's profile while they are on the team; someone who left no longer reaches their old tasks."""
    return TeamMember.objects.filter(is_current(now), user=user).first()


def _visible(user: AppUser, now: datetime) -> QuerySet[Task]:
    """Tasks in scopes the person manages, plus their own tasks in scopes any live grant covers."""
    actor = load_actor(user)
    if not any(grant.is_live(now) for grant in actor.grants):
        authorize(user, Action.TEAM_MANAGE, AuthorizationContext(now=now))
    managed = coverage_of(actor, RULES[Action.TEAM_MANAGE].roles, now)
    held = coverage_of(actor, EVERY_ROLE, now)
    member = _own_profile(user, now)
    condition = _covered(managed)
    if member is not None:
        joined = TaskCollaborator.objects.filter(member=member).values("task_id")
        condition = Q(pk__in=Task.objects.filter(condition).values("pk")) | (
            _covered(held) & (Q(owner=member) | Q(pk__in=joined))
        )
    return Task.objects.filter(condition)


def is_participant(user: AppUser, task: Task, now: datetime) -> bool:
    member = _own_profile(user, now)
    return member is not None and (task.owner_id == member.pk or task.collaborations.filter(member=member).exists())


def list_tasks(
    user: AppUser,
    *,
    cursor: str | None,
    limit: int,
    event_id: uuid.UUID | None = None,
    state: TaskState | None = None,
    now: datetime | None = None,
) -> CursorPage[Task]:
    tasks = _visible(user, now or timezone.now())
    if event_id is not None:
        tasks = tasks.filter(event_id=event_id)
    if state is not None:
        tasks = tasks.filter(state=state.value)
    return cursor_page(tasks.prefetch_related("collaborations"), TASKS, cursor=cursor, limit=limit)


def get_task(user: AppUser, task_id: uuid.UUID, now: datetime | None = None) -> Task:
    task = _visible(user, now or timezone.now()).filter(pk=task_id).first()
    if task is None:
        raise NotFoundError()
    return task


def task_history(
    user: AppUser, task_id: uuid.UUID, *, cursor: str | None, limit: int, now: datetime | None = None
) -> CursorPage[TaskChange]:
    return cursor_page(get_task(user, task_id, now).history.all(), HISTORY, cursor=cursor, limit=limit)

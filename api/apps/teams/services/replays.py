"""Whether a stored response may be sent again to a retry of the same request.

A record its caller could change yesterday may be closed to them now, so each check asks for today's access to
the record and for the right the write needed."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime

from apps.identity.domain.policy import RULES, Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import NotFoundError, PermissionDeniedError
from apps.teams.domain.enums import TaskCommand
from apps.teams.domain.rules import Authority
from apps.teams.services.context import (
    DUTY,
    MEMBER,
    TASK,
    Caller,
    duty_target,
    finish,
    hold,
    task_target,
    visible_duties,
    visible_members,
    visible_tasks,
    writing,
)
from apps.teams.services.tasks import transition_authority


@contextmanager
def _rechecking(user: AppUser, now: datetime) -> Iterator[Caller]:
    with writing(user, now) as caller:
        hold(caller)
        yield caller


def _sent_again(
    caller: Caller, authority: Authority, kind: str, record_id: uuid.UUID, reads: Iterable[uuid.UUID] | None = None
) -> None:
    finish(caller, authority, "team.replay", kind, record_id, {}, reads=reads)


def confirm_member_replay(
    user: AppUser, member_id: uuid.UUID, action: Action, *, shows_account: bool, now: datetime
) -> None:
    with _rechecking(user, now) as caller:
        authority = caller.authorize(action)
        if not visible_members(caller).filter(pk=member_id).exists():
            raise NotFoundError("Team member not found.")
        if shows_account and not caller.may_see_accounts():
            raise PermissionDeniedError(RULES[Action.ACCESS_VIEW].refusal)
        _sent_again(caller, authority, MEMBER, member_id)


def confirm_deletion_replay(user: AppUser, member_id: uuid.UUID, *, now: datetime) -> None:
    """The member is gone, so only the right to delete them can be asked for again."""
    with _rechecking(user, now) as caller:
        authority = caller.authorize(Action.TEAM_DELETE)
        _sent_again(caller, authority, MEMBER, member_id, reads=())


def confirm_duty_replay(user: AppUser, duty_id: uuid.UUID, *, now: datetime) -> None:
    with _rechecking(user, now) as caller:
        duty = visible_duties(caller).filter(pk=duty_id).first()
        if duty is None:
            raise NotFoundError("Duty not found.")
        authority = caller.authorize(Action.TEAM_MANAGE, duty_target(duty.scope_type, duty.scope_id))
        people = [one for one in (duty.member_id, duty.handover_to_member_id) if one is not None]
        _sent_again(caller, authority, DUTY, duty_id, reads=people)


def confirm_task_replay(
    user: AppUser, task_id: uuid.UUID, *, command: TaskCommand | None = None, now: datetime
) -> None:
    """``command`` is the step that was taken, which someone on the task may take without running its scope."""
    with _rechecking(user, now) as caller:
        task = visible_tasks(caller).filter(pk=task_id).first()
        if task is None:
            raise NotFoundError("Task not found.")
        if command is None:
            target = task_target(task.event_scope_id, task.session_scope_id)
            authority = caller.authorize(Action.TEAM_MANAGE, target)
        else:
            authority = transition_authority(caller, task, command)
        _sent_again(caller, authority, TASK, task_id)

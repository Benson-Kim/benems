"""Creating, changing, moving and archiving tasks. Every step a task takes is written to its history."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import NotFoundError, PreconditionFailedError, ValidationError
from apps.platform.domain.text import normalize_label
from apps.platform.http.etag import IfMatch
from apps.teams.domain import rules
from apps.teams.domain.enums import TaskChangeKind, TaskCommand, TaskState
from apps.teams.domain.errors import TaskArchivedError, TaskClosedError, TaskNotArchivedError
from apps.teams.models import Task, TaskChange, TaskCollaborator, TeamMember
from apps.teams.services.context import (
    MEMBER,
    TASK,
    Caller,
    Held,
    Notice,
    Target,
    as_participant,
    finish,
    hold,
    linking,
    own_member,
    task_target,
    visible_tasks,
    writing,
)
from apps.teams.services.queries import TaskView, task_view

TASK_ASSIGNED = "team.task.assigned"


@dataclass(frozen=True, slots=True)
class NewTask:
    title: str
    owner_id: uuid.UUID
    description: str = ""
    collaborator_ids: Collection[uuid.UUID] = field(default_factory=tuple)
    event_id: uuid.UUID | None = None
    session_id: uuid.UUID | None = None
    graduate_id: uuid.UUID | None = None
    due_date: date | None = None
    required_for_event: bool = False


def _check_registered(held: Held, target: Target) -> None:
    """The caller named the event of a session themselves, so their authority over it counts only when the
    session really belongs to it."""
    if target.scope_id is None:
        return
    node = held.scopes.get(target.scope_id)
    if node is None or node.kind != target.kind.value:
        raise ValidationError("That event or retreat session is not registered.")
    if target.event_id is not None and node.parent_id != target.event_id:
        raise ValidationError("That retreat session is not part of the event.")


def _find(caller: Caller, task_id: uuid.UUID) -> Task:
    found = visible_tasks(caller).filter(pk=task_id).first()
    if found is None:
        raise NotFoundError("Task not found.")
    return found


def _lock(caller: Caller, seen: Task, expected: IfMatch) -> Task:
    with caller.elevated():
        task = Task.objects.select_for_update().get(pk=seen.pk)
    if not visible_tasks(caller).filter(pk=task.pk).exists():
        raise NotFoundError("Task not found.")
    # Authority was decided, and other rows locked, for the task as it was seen before this lock.
    if task.version != seen.version:
        raise PreconditionFailedError()
    expected.check(task.version)
    return task


def _target(task: Task) -> Target:
    return task_target(task.event_scope_id, task.session_scope_id)


def _collaborators(caller: Caller, task: Task) -> frozenset[uuid.UUID]:
    with caller.elevated():
        return frozenset(TaskCollaborator.objects.filter(task=task).values_list("member_id", flat=True))


def _record(
    caller: Caller, task: Task, kind: TaskChangeKind, to_value: str, *, from_value: str = "", reason: str = ""
) -> None:
    with caller.elevated():
        TaskChange.objects.create(
            task=task,
            kind=kind.value,
            actor_user=caller.user,
            from_value=from_value,
            to_value=to_value,
            reason=reason,
            occurred_at=task.updated_at,
        )


def _add_people(caller: Caller, task: Task, member_ids: Iterable[uuid.UUID]) -> None:
    with caller.elevated():
        TaskCollaborator.objects.bulk_create(
            TaskCollaborator(task=task, member_id=member_id, added_by=caller.user, added_at=caller.now)
            for member_id in sorted(member_ids)
        )


def _assigned(task: Task, owner_id: uuid.UUID) -> Notice:
    return Notice(TASK_ASSIGNED, {"task_id": str(task.pk), "member_id": str(owner_id)})


def _finish(
    caller: Caller,
    authority: rules.Authority,
    action: str,
    task: Task,
    metadata: Mapping[str, Any],
    notices: Iterable[Notice] = (),
) -> TaskView:
    view = task_view(caller, task)
    finish(caller, authority, f"team.task.{action}", TASK, task.pk, metadata, notices=notices)
    return view


def _members(held: Held, member_ids: Iterable[uuid.UUID]) -> list[TeamMember]:
    return [held.member(member_id) for member_id in member_ids]


def create_task(user: AppUser, new: NewTask, *, now: datetime) -> TaskView:
    rules.check_task(
        owner_id=new.owner_id,
        collaborator_ids=new.collaborator_ids,
        required_for_event=new.required_for_event,
        event_id=new.event_id,
        session_id=new.session_id,
    )
    target = task_target(new.event_id, new.session_id)
    people = {new.owner_id, *new.collaborator_ids}
    with writing(user, now) as caller:
        caller.authorize(Action.TEAM_MANAGE, target)
        held = hold(
            caller,
            joining={MEMBER: people, **linking(new.graduate_id)},
            scopes=target.scope_ids,
            members=people,
        )
        authority = caller.authorize(Action.TEAM_MANAGE, target)
        _check_registered(held, target)
        rules.check_takes_work([member.facts for member in _members(held, people)], caller.today)
        task = Task(
            title=normalize_label(new.title),
            description=new.description,
            owner=held.member(new.owner_id),
            graduate_id=new.graduate_id,
            due_date=new.due_date,
            required_for_event=new.required_for_event,
            created_by=user,
            updated_by=user,
            created_at=now,
            updated_at=now,
        )
        task.place(new.event_id, new.session_id)
        with caller.elevated():
            task.save(force_insert=True)
        _record(caller, task, TaskChangeKind.CREATED, str(new.owner_id))
        _add_people(caller, task, new.collaborator_ids)
        return _finish(
            caller,
            authority,
            "create",
            task,
            {"owner_id": str(new.owner_id), "collaborators": len(new.collaborator_ids)},
            [_assigned(task, new.owner_id)],
        )


def _joining(task: Task, before: frozenset[uuid.UUID], changes: Mapping[str, Any]) -> frozenset[uuid.UUID]:
    """The people this change gives the task to, a collaborator who becomes its owner included. Those already on it
    may otherwise stay after they leave the team."""
    owner_id = changes.get("owner_id", task.owner_id)
    added = frozenset(changes.get("collaborator_ids", before)) - before
    return added if owner_id == task.owner_id else added | {owner_id}


def update_task(
    user: AppUser, task_id: uuid.UUID, changes: Mapping[str, Any], *, expected: IfMatch, now: datetime
) -> TaskView:
    """``changes`` holds only the fields to change, named as in ``NewTask``. A task that moves needs authority
    where it was and where it goes, so nobody can take a task out of someone else's event."""
    with writing(user, now) as caller:
        seen = _find(caller, task_id)
        before = _target(seen)
        event_id = changes.get("event_id", seen.event_scope_id)
        session_id = changes.get("session_id", seen.session_scope_id)
        after = task_target(event_id, session_id)
        for target in (before, after):
            caller.authorize(Action.TEAM_MANAGE, target)
        joining = _joining(seen, _collaborators(caller, seen), changes)
        held = hold(
            caller,
            joining={MEMBER: joining, **linking(changes.get("graduate_id"))},
            scopes=before.scope_ids | after.scope_ids,
            members=joining,
        )
        task = _lock(caller, seen, expected)
        caller.authorize(Action.TEAM_MANAGE, before)
        authority = caller.authorize(Action.TEAM_MANAGE, after)
        if task.archived_at is not None:
            raise TaskArchivedError()
        if TaskState(task.state) in rules.CLOSED_STATES:
            raise TaskClosedError()
        if not changes:
            raise ValidationError("Send at least one field to change.")

        placed = _collaborators(caller, task)
        wanted = frozenset(changes.get("collaborator_ids", placed))
        former_owner, owner_id = task.owner_id, changes.get("owner_id", task.owner_id)
        rules.check_task(
            owner_id=owner_id,
            collaborator_ids=changes.get("collaborator_ids", placed),
            required_for_event=changes.get("required_for_event", task.required_for_event),
            event_id=event_id,
            session_id=session_id,
        )
        if after != before:
            _check_registered(held, after)
        rules.check_takes_work([member.facts for member in _members(held, joining)], caller.today)

        for name in ("description", "graduate_id", "due_date", "required_for_event"):
            if name in changes:
                setattr(task, name, changes[name])
        if "title" in changes:
            task.title = normalize_label(changes["title"])
        task.owner_id = owner_id
        task.place(event_id, session_id)
        task.touch(user, now)
        with caller.elevated():
            # A collaborator who becomes the owner leaves the collaborators first.
            TaskCollaborator.objects.filter(task=task, member_id__in=placed - wanted).delete()
            task.save()
        notices = []
        if owner_id != former_owner:
            _record(caller, task, TaskChangeKind.ASSIGNED, str(owner_id), from_value=str(former_owner))
            notices.append(_assigned(task, owner_id))
        _add_people(caller, task, wanted - placed)
        return _finish(caller, authority, "update", task, {"fields": sorted(changes)}, notices)


def transition_authority(caller: Caller, task: Task, command: TaskCommand) -> rules.Authority:
    target = _target(task)
    manager = caller.authorize(Action.TEAM_MANAGE, target) if caller.may(Action.TEAM_MANAGE, target) else None
    own = own_member(caller)
    takes_part = own is not None and (own.pk == task.owner_id or own.pk in _collaborators(caller, task))
    return rules.decide_task_transition_authority(
        command,
        manager=manager,
        participant=as_participant(caller, own) if own is not None and takes_part else None,
        today=caller.today,
    )


def transition_task(
    user: AppUser, task_id: uuid.UUID, command: TaskCommand, reason: str, *, expected: IfMatch, now: datetime
) -> TaskView:
    with writing(user, now) as caller:
        seen = _find(caller, task_id)
        transition_authority(caller, seen, command)
        own = own_member(caller)
        # A caller who acts as someone on the task stays that person until the task has moved.
        hold(caller, scopes=_target(seen).scope_ids, members=[own.pk] if own else [])
        task = _lock(caller, seen, expected)
        authority = transition_authority(caller, task, command)
        if task.archived_at is not None:
            raise TaskArchivedError()
        before = TaskState(task.state)
        after = rules.move_task(before, command, reason)
        task.move_to(after, user, now)
        with caller.elevated():
            task.save()
        _record(caller, task, TaskChangeKind.TRANSITION, after.value, from_value=before.value, reason=reason)
        return _finish(
            caller,
            authority,
            command.lower(),
            task,
            {"from_state": before.value, "to_state": after.value, "as_participant": authority.as_participant},
        )


def _locked_by_manager(caller: Caller, task_id: uuid.UUID, expected: IfMatch) -> tuple[Task, rules.Authority]:
    seen = _find(caller, task_id)
    target = _target(seen)
    caller.authorize(Action.TEAM_MANAGE, target)
    hold(caller, scopes=target.scope_ids)
    task = _lock(caller, seen, expected)
    return task, caller.authorize(Action.TEAM_MANAGE, target)


def archive_task(user: AppUser, task_id: uuid.UUID, reason: str, *, expected: IfMatch, now: datetime) -> TaskView:
    with writing(user, now) as caller:
        task, authority = _locked_by_manager(caller, task_id, expected)
        if task.archived_at is not None:
            raise TaskArchivedError("This task is already archived.")
        task.archive(reason, user, now)
        with caller.elevated():
            task.save()
        return _finish(caller, authority, "archive", task, {"state": task.state})


def restore_task(user: AppUser, task_id: uuid.UUID, *, expected: IfMatch, now: datetime) -> TaskView:
    with writing(user, now) as caller:
        task, authority = _locked_by_manager(caller, task_id, expected)
        if task.archived_at is None:
            raise TaskNotArchivedError()
        task.restore(user, now)
        with caller.elevated():
            task.save()
        return _finish(caller, authority, "restore", task, {"state": task.state})

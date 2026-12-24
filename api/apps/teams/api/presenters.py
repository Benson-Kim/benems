"""Team profiles and tasks as the API describes them."""

from __future__ import annotations

from apps.teams.api import schemas as s
from apps.teams.domain.tasks import TaskState
from apps.teams.models import Task, TaskChange, TeamMember


def member_response(member: TeamMember) -> s.TeamMemberResponse:
    return s.TeamMemberResponse(
        id=member.pk,
        version=member.version,
        name=member.name,
        user_id=member.user_id,
        active_until=member.active_until,
        archived_at=member.archived_at,
        archive_reason=member.archive_reason,
        created_at=member.created_at,
        updated_at=member.updated_at,
    )


def task_response(task: Task) -> s.TaskResponse:
    return s.TaskResponse(
        id=task.pk,
        version=task.version,
        title=task.title,
        description=task.description,
        owner_id=task.owner_id,
        collaborator_ids=sorted(joined.member_id for joined in task.collaborations.all()),
        event_id=task.event_id,
        due=task.due,
        required_for_event=task.required_for_event,
        state=TaskState(task.state),
        completed_at=task.completed_at,
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


def change_response(change: TaskChange) -> s.TaskChangeResponse:
    return s.TaskChangeResponse(
        kind=change.kind,
        from_value=change.from_value,
        to_value=change.to_value,
        reason=change.reason,
        actor_id=change.actor_id,
        created_at=change.created_at,
    )

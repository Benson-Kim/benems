"""Turns what the services return into responses."""

from __future__ import annotations

from dataclasses import asdict

from apps.teams.api.schemas.duties import DutyHandoverResponse, DutyListResponse, DutyResponse
from apps.teams.api.schemas.members import TeamMemberListResponse, TeamMemberResponse, TeamSummaryResponse
from apps.teams.api.schemas.tasks import (
    TaskCollaboratorResponse,
    TaskHistoryListResponse,
    TaskHistoryResponse,
    TaskListResponse,
    TaskResponse,
)
from apps.teams.domain.enums import DutyScopeType, DutyType, TaskState
from apps.teams.services.queries import DutyView, HistoryStep, Listing, MemberView, Summary, TaskView


def member(view: MemberView) -> TeamMemberResponse:
    row = view.member
    return TeamMemberResponse(
        id=row.pk,
        name=row.name,
        status=view.status,
        county=row.county,
        since=row.since,
        active_until=row.active_until,
        on_leave=row.on_leave,
        volunteer_roles=view.volunteer_roles,
        graduate_id=row.graduate_id,
        has_login=view.has_login,
        user_id=view.user_id,
        current_duties=view.current_duties,
        open_tasks=view.open_tasks,
        archived_at=row.archived_at,
        archive_reason=row.archive_reason,
        version=row.version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def members(page: Listing[MemberView]) -> TeamMemberListResponse:
    return TeamMemberListResponse(items=[member(view) for view in page.items], next_cursor=page.next_cursor)


def summary(counts: Summary) -> TeamSummaryResponse:
    return TeamSummaryResponse.model_validate(asdict(counts))


def duty(view: DutyView) -> DutyResponse:
    row = view.duty
    return DutyResponse(
        id=row.pk,
        member_id=row.member_id,
        member_name=view.member_name,
        duty=DutyType(row.duty),
        scope_type=DutyScopeType(row.scope_type),
        scope_id=row.scope_id,
        scope_name=view.scope_name,
        from_date=row.from_date,
        until_date=row.until_date,
        period=view.period,
        handover_to_member_id=row.handover_to_member_id,
        handover_to_member_name=view.handover_to_member_name,
        can_manage=view.can_manage,
        version=row.version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def duties(page: Listing[DutyView]) -> DutyListResponse:
    return DutyListResponse(items=[duty(view) for view in page.items], next_cursor=page.next_cursor)


def handover(handed_over: DutyView, next_duty: DutyView) -> DutyHandoverResponse:
    return DutyHandoverResponse(handed_over=duty(handed_over), next_duty=duty(next_duty))


def task(view: TaskView) -> TaskResponse:
    row = view.task
    return TaskResponse(
        id=row.pk,
        title=row.title,
        description=row.description,
        state=TaskState(row.state),
        owner_id=row.owner_id,
        owner_name=view.owner_name,
        collaborators=[
            TaskCollaboratorResponse(member_id=person.member_id, name=person.name) for person in view.collaborators
        ],
        event_id=row.event_scope_id,
        event_name=view.event_name,
        session_id=row.session_scope_id,
        session_name=view.session_name,
        graduate_id=row.graduate_id,
        due_date=row.due_date,
        is_overdue=view.is_overdue,
        required_for_event=row.required_for_event,
        completed_at=row.completed_at,
        can_manage=view.can_manage,
        allowed_commands=view.allowed_commands,
        archived_at=row.archived_at,
        archive_reason=row.archive_reason,
        version=row.version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def tasks(page: Listing[TaskView]) -> TaskListResponse:
    return TaskListResponse(items=[task(view) for view in page.items], next_cursor=page.next_cursor)


def history(page: Listing[HistoryStep]) -> TaskHistoryListResponse:
    return TaskHistoryListResponse(
        items=[TaskHistoryResponse.model_validate(asdict(step)) for step in page.items], next_cursor=page.next_cursor
    )

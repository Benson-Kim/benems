from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, ClassVar

from pydantic import Field, StringConstraints

from apps.identity.api.schemas import CursorQuery, Strict
from apps.platform.api.changes import Changes
from apps.teams.domain.tasks import MAX_TEXT, MAX_TITLE, TaskCommand, TaskState

MAX_COLLABORATORS = 50

MemberName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
TaskTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TITLE)]
TaskText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_TEXT)]
Collaborators = Annotated[list[uuid.UUID], Field(max_length=MAX_COLLABORATORS)]


class TeamMemberQuery(CursorQuery):
    archived: bool = False


class TeamMemberCreate(Strict):
    name: MemberName
    active_until: date | None = None


class TeamMemberUpdate(Changes):
    CLEARABLE: ClassVar[frozenset[str]] = frozenset({"active_until"})

    name: MemberName | None = None
    active_until: date | None = None


class TeamMemberAccount(Strict):
    """The sign-in account behind the profile; null removes it."""

    user_id: uuid.UUID | None


class ArchiveRequest(Strict):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class TeamMemberResponse(Strict):
    id: uuid.UUID
    version: int
    name: str
    user_id: uuid.UUID | None
    active_until: date | None
    archived_at: datetime | None
    archive_reason: str
    created_at: datetime
    updated_at: datetime


class TeamMemberListResponse(Strict):
    items: list[TeamMemberResponse]
    next_cursor: str | None


class TaskQuery(CursorQuery):
    event_id: uuid.UUID | None = None
    state: TaskState | None = None


class TaskCreate(Strict):
    title: TaskTitle
    description: TaskText = ""
    owner_id: uuid.UUID
    collaborator_ids: Collaborators = Field(default_factory=list)
    event_id: uuid.UUID | None = None
    due: date | None = None
    required_for_event: bool = False


class TaskUpdate(Changes):
    CLEARABLE: ClassVar[frozenset[str]] = frozenset({"event_id", "due"})

    title: TaskTitle | None = None
    description: TaskText | None = None
    owner_id: uuid.UUID | None = None
    collaborator_ids: Collaborators | None = None
    event_id: uuid.UUID | None = None
    due: date | None = None
    required_for_event: bool | None = None


class TaskTransition(Strict):
    command: TaskCommand
    reason: TaskText = ""


class TaskResponse(Strict):
    id: uuid.UUID
    version: int
    title: str
    description: str
    owner_id: uuid.UUID
    collaborator_ids: list[uuid.UUID]
    event_id: uuid.UUID | None
    due: date | None
    required_for_event: bool
    state: TaskState
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class TaskListResponse(Strict):
    items: list[TaskResponse]
    next_cursor: str | None


class TaskChangeResponse(Strict):
    kind: str
    from_value: str
    to_value: str
    reason: str
    actor_id: uuid.UUID
    created_at: datetime


class TaskHistoryResponse(Strict):
    items: list[TaskChangeResponse]
    next_cursor: str | None

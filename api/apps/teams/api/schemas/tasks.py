from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, ClassVar, Literal

from pydantic import Field

from apps.identity.api.schemas import CursorQuery, Strict
from apps.teams.api.schemas.common import (
    OptionalReason,
    Patch,
    Reason,
    Record,
    SearchText,
    TaskChangeKindValue,
    TaskCommandValue,
    TaskDescription,
    TaskStateValue,
    TaskTitle,
    UtcDatetime,
)
from apps.teams.domain.rules import MAX_COLLABORATORS

Collaborators = Annotated[list[uuid.UUID], Field(max_length=MAX_COLLABORATORS)]


class TaskQuery(CursorQuery):
    search: SearchText | None = Field(default=None, description="Part of a title or description.")
    state: TaskStateValue | None = None
    open_only: bool = False
    overdue: bool = False
    owner_id: uuid.UUID | None = None
    mine: bool = Field(default=False, description="Only tasks the caller owns or collaborates on.")
    event_id: uuid.UUID | None = None
    session_id: uuid.UUID | None = None
    graduate_id: uuid.UUID | None = None
    required_for_event: bool | None = None
    archived: bool = False
    sort: Literal["-created_at", "created_at", "title", "-updated_at"] = "-created_at"


class TaskCreate(Strict):
    title: TaskTitle
    description: TaskDescription = ""
    owner_id: uuid.UUID = Field(description="The team member responsible for the task.")
    collaborator_ids: Collaborators = Field(default_factory=list)
    event_id: uuid.UUID | None = None
    session_id: uuid.UUID | None = Field(default=None, description="A retreat session of the event.")
    graduate_id: uuid.UUID | None = None
    due_date: date | None = None
    required_for_event: bool = False


class TaskPatch(Patch):
    CLEARABLE: ClassVar[frozenset[str]] = frozenset({"event_id", "session_id", "graduate_id", "due_date"})

    title: TaskTitle | None = None
    description: TaskDescription | None = None
    owner_id: uuid.UUID | None = None
    collaborator_ids: Collaborators | None = Field(default=None, description="The whole list, when it changes.")
    event_id: uuid.UUID | None = None
    session_id: uuid.UUID | None = None
    graduate_id: uuid.UUID | None = None
    due_date: date | None = None
    required_for_event: bool | None = None


class TaskTransition(Strict):
    command: TaskCommandValue
    reason: OptionalReason = Field(default="", description="Required to block, cancel or reopen a task.")


class TaskArchive(Strict):
    reason: Reason


class TaskCollaboratorResponse(Record):
    member_id: uuid.UUID
    name: str


class TaskResponse(Record):
    id: uuid.UUID
    title: str
    description: str
    state: TaskStateValue
    owner_id: uuid.UUID
    owner_name: str
    collaborators: list[TaskCollaboratorResponse]
    event_id: uuid.UUID | None
    event_name: str | None
    session_id: uuid.UUID | None
    session_name: str | None
    graduate_id: uuid.UUID | None
    due_date: date | None
    is_overdue: bool
    required_for_event: bool
    completed_at: UtcDatetime | None
    can_manage: bool = Field(description="Whether the caller may change, archive or restore this task.")
    allowed_commands: list[TaskCommandValue] = Field(description="The steps the caller may take now.")
    archived_at: UtcDatetime | None
    archive_reason: str
    version: int
    created_at: UtcDatetime
    updated_at: UtcDatetime


class TaskListResponse(Record):
    items: list[TaskResponse]
    next_cursor: str | None


class TaskHistoryResponse(Record):
    id: uuid.UUID
    kind: TaskChangeKindValue
    from_state: TaskStateValue | None
    to_state: TaskStateValue | None
    from_owner_name: str | None
    to_owner_name: str | None
    reason: str
    actor_name: str
    occurred_at: UtcDatetime


class TaskHistoryListResponse(Record):
    items: list[TaskHistoryResponse]
    next_cursor: str | None

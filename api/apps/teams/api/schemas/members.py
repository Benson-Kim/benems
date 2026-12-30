from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, ClassVar, Literal

from pydantic import Field

from apps.identity.api.schemas import CursorQuery, Strict
from apps.teams.api.schemas.common import (
    County,
    MemberName,
    Patch,
    Reason,
    Record,
    SearchText,
    TeamMemberStatusValue,
    TeamVolunteerRoleValue,
    UtcDatetime,
)

VolunteerRoles = Annotated[list[TeamVolunteerRoleValue], Field(max_length=3)]


class TeamMemberQuery(CursorQuery):
    search: SearchText | None = Field(default=None, description="Part of a name or county.")
    status: TeamMemberStatusValue | None = None
    volunteer_role: TeamVolunteerRoleValue | None = None
    volunteers_only: bool = False
    archived: bool = Field(default=False, description="The archived list instead of the current one.")
    sort: Literal["name", "-name", "-created_at"] = "name"


class TeamMemberCreate(Strict):
    name: MemberName
    county: County = ""
    since: date | None = None
    active_until: date | None = None
    on_leave: bool = False
    graduate_id: uuid.UUID | None = None
    volunteer_roles: VolunteerRoles = Field(default_factory=list)


class TeamMemberPatch(Patch):
    CLEARABLE: ClassVar[frozenset[str]] = frozenset({"since", "active_until", "graduate_id"})

    name: MemberName | None = None
    county: County | None = None
    since: date | None = None
    active_until: date | None = None
    on_leave: bool | None = None
    graduate_id: uuid.UUID | None = None
    volunteer_roles: VolunteerRoles | None = None


class TeamMemberArchive(Strict):
    reason: Reason


class TeamMemberAccountLink(Strict):
    user_id: uuid.UUID


class TeamMemberResponse(Record):
    id: uuid.UUID
    name: str
    status: TeamMemberStatusValue
    county: str
    since: date | None
    active_until: date | None
    on_leave: bool
    volunteer_roles: list[TeamVolunteerRoleValue]
    graduate_id: uuid.UUID | None
    has_login: bool
    user_id: uuid.UUID | None = Field(description="Null unless the caller administers accounts.")
    current_duties: int = Field(description="Duties held today that the caller may see.")
    open_tasks: int = Field(description="Open tasks owned that the caller may see.")
    archived_at: UtcDatetime | None
    archive_reason: str
    version: int
    created_at: UtcDatetime
    updated_at: UtcDatetime


class TeamMemberListResponse(Record):
    items: list[TeamMemberResponse]
    next_cursor: str | None


class MyTeamMemberResponse(Record):
    member: TeamMemberResponse | None = Field(description="Null when no current team member uses this account.")


class TeamMemberCounts(Record):
    active: int
    on_leave: int
    inactive: int
    without_login: int


class TeamVolunteerCounts(Record):
    total: int
    active: int
    on_leave: int
    case_owners: int


class TeamTaskCounts(Record):
    total: int
    open: int
    blocked: int
    overdue: int


class CaseOwnersResponse(Record):
    names: list[str] = Field(description="Active team members who take cases, by name only.")


class TeamSummaryResponse(Record):
    as_of: date = Field(description="The organization's calendar day the counts are for.")
    members: TeamMemberCounts
    volunteers: TeamVolunteerCounts
    current_duties: int
    tasks: TeamTaskCounts

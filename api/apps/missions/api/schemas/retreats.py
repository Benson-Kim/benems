from __future__ import annotations

import uuid
from datetime import date

from pydantic import Field, model_validator

from apps.identity.api.endpoints import Changes, CursorResponse, optional
from apps.identity.api.schemas import CursorQuery, Strict
from apps.missions.api.schemas import common as c
from apps.missions.domain.enums import VolunteerRole
from apps.missions.domain.rules import DEFAULT_BUFFER_MINUTES


class RetreatCreate(Strict):
    title: c.Title = "Retreat"
    first_date: date | None = Field(default=None, description="The other two days follow it.")
    venue: c.Venue = ""
    owner_id: uuid.UUID | None = None


class RetreatHeading(Strict):
    """All that someone who runs only one day is told of the retreat around it."""

    id: uuid.UUID
    title: str
    phase: c.EventPhaseValue
    starts_on: date | None
    ends_on: date | None


class RetreatDayUpdate(Changes):
    """The date moves with the programme: send it to the reschedule endpoint of the mission trip."""

    venue: c.Venue = optional()
    state: c.RetreatDayStateValue = optional()


class RetreatDayResponse(Strict):
    id: uuid.UUID
    version: int
    retreat: RetreatHeading
    day_number: int
    local_date: date | None
    venue: str
    state: c.RetreatDayStateValue
    can_edit: bool
    can_record: bool
    can_plan_counts: bool


class RetreatDayList(Strict):
    items: list[RetreatDayResponse]


class RetreatSessionCreate(Strict):
    title: c.Title
    objective: c.Objective = ""
    start_time: c.LocalTime | None = None
    end_time: c.LocalTime | None = None
    owner_id: uuid.UUID | None = None


class RetreatSessionUpdate(Changes):
    title: c.Title = optional()
    objective: c.Objective = optional()
    start_time: c.LocalTime | None = None
    end_time: c.LocalTime | None = None
    owner_id: uuid.UUID | None = None
    state: c.SessionStateValue = optional()


class SessionDayHeading(Strict):
    id: uuid.UUID
    day_number: int
    local_date: date | None
    venue: str
    state: c.RetreatDayStateValue = Field(
        description="A session keeps its own state when its day is cancelled, but it does not take place."
    )


class RetreatSessionResponse(Strict):
    id: uuid.UUID
    version: int
    retreat: RetreatHeading
    day: SessionDayHeading
    title: str
    objective: str
    start_time: c.LocalTime | None
    end_time: c.LocalTime | None
    owner_id: uuid.UUID | None
    owner_name: str
    state: c.SessionStateValue
    can_edit: bool


class RetreatSessionList(Strict):
    items: list[RetreatSessionResponse]


class AttendanceEntry(Strict):
    participation_id: uuid.UUID
    attendance: c.AttendanceValue
    version: int | None = Field(default=None, ge=1, description="The entry's version; null when there is none yet.")


class AttendanceRecord(Strict):
    entries: list[AttendanceEntry] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def _each_person_once(self) -> AttendanceRecord:
        if len({entry.participation_id for entry in self.entries}) != len(self.entries):
            raise ValueError("Name each person once.")
        return self


class AttendanceResponse(Strict):
    participation_id: uuid.UUID
    member_id: uuid.UUID
    member_name: str
    group: c.PrimaryGroupValue
    attendance: c.AttendanceValue
    version: int | None


class AttendancePage(CursorResponse):
    items: list[AttendanceResponse]


class SchoolCountCreate(Strict):
    """Pupils are counted, never named. Fields that would describe one are refused."""

    school_id: uuid.UUID
    planned_count: c.Count | None = None
    custodian_id: uuid.UUID | None = Field(default=None, description="The adult who keeps the school's own list.")
    roster_reference: c.RosterReference = Field(default="", description="Of the school's own list, such as RST-27-KB.")


class SchoolCountUpdate(Changes):
    planned_count: c.Count | None = Field(default=None, description="Starts a new revision of the plan.")
    actual_count: c.Count | None = None
    custodian_id: uuid.UUID | None = None
    roster_reference: c.RosterReference = optional()


class SchoolCountResponse(Strict):
    id: uuid.UUID
    version: int
    day_id: uuid.UUID
    school_id: uuid.UUID
    school_name: str
    planned_count: int | None
    actual_count: int | None
    custodian_id: uuid.UUID | None
    custodian_name: str
    roster_reference: str


class SchoolCountPage(CursorResponse):
    items: list[SchoolCountResponse]


class AssignmentQuery(CursorQuery):
    day_id: uuid.UUID | None = None
    session_id: uuid.UUID | None = None
    status: c.AssignmentStatusValue | None = None


class AssignmentCreate(Strict):
    member_id: uuid.UUID
    role: c.VolunteerRoleValue = VolunteerRole.SUPPORT
    exclusive: bool = Field(default=True, description="Whether it needs all of the volunteer's attention.")
    day_id: uuid.UUID | None = None
    session_id: uuid.UUID | None = Field(default=None, description="The session then sets the times.")
    starts_at: c.Instant | None = None
    ends_at: c.Instant | None = None
    buffer_before: c.BufferMinutes = Field(default=DEFAULT_BUFFER_MINUTES, description="Minutes kept free before.")
    buffer_after: c.BufferMinutes = Field(default=DEFAULT_BUFFER_MINUTES, description="Minutes kept free after.")


class AssignmentResponse(Strict):
    id: uuid.UUID
    version: int
    event_id: uuid.UUID
    day_id: uuid.UUID | None
    session_id: uuid.UUID | None
    place: str
    member_id: uuid.UUID
    member_name: str
    role: c.VolunteerRoleValue
    exclusive: bool
    status: c.AssignmentStatusValue
    starts_at: c.Instant
    ends_at: c.Instant
    buffer_before: int
    buffer_after: int
    can_edit: bool


class AssignmentPage(CursorResponse):
    items: list[AssignmentResponse]

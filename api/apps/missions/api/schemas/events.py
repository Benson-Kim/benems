from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import Field

from apps.identity.api.endpoints import Changes, CursorResponse, optional
from apps.identity.api.schemas import CursorQuery, Strict
from apps.missions.api.schemas import common as c
from apps.missions.domain.enums import LogisticsCategory, PrimaryGroup, Rsvp


class EventQuery(CursorQuery):
    type: c.EventTypeValue | None = None
    phase: c.EventPhaseValue | None = None
    parent_event_id: uuid.UUID | None = Field(default=None, description="Only the parts of this mission trip.")
    search: c.SearchText = Field(default="", description="Part of a title or a venue.")
    archived: bool = False


class EventCreate(Strict):
    type: c.EventTypeValue = Field(description="Mission trips, school visits and retreats have their own endpoints.")
    title: c.Title
    parent_event_id: uuid.UUID | None = Field(default=None, description="The mission trip it is part of.")
    edition: c.Edition = ""
    owner_id: uuid.UUID | None = Field(default=None, description="The team member responsible.")
    starts_on: date | None = None
    ends_on: date | None = None
    local_time: c.LocalTime | None = None
    time_zone: c.TimeZoneName = "Africa/Nairobi"
    venue: c.Venue = ""


class EventUpdate(Changes):
    """The phase is not changed here: send the step to take to the transition endpoint."""

    title: c.Title = optional()
    edition: c.Edition = optional()
    owner_id: uuid.UUID | None = None
    starts_on: date | None = None
    ends_on: date | None = None
    local_time: c.LocalTime | None = None
    time_zone: c.TimeZoneName = optional()
    venue: c.Venue = optional()
    actual_date: date | None = None
    outcome: c.Outcome = optional()


class EventTransition(Strict):
    command: c.PhaseCommandValue


class EventResponse(Strict):
    id: uuid.UUID
    version: int
    type: c.EventTypeValue
    title: str
    edition: str
    parent_event_id: uuid.UUID | None
    owner_id: uuid.UUID | None
    owner_name: str
    phase: c.EventPhaseValue
    starts_on: date | None
    ends_on: date | None
    local_time: c.LocalTime | None
    time_zone: str
    venue: str
    actual_date: date | None
    outcome: str
    can_edit: bool
    can_record: bool = Field(description="Whether the caller may record who came.")
    allowed_commands: list[c.PhaseCommandValue]
    completable_from: date | None = Field(
        description="The last day of a trip under way, for a caller who may complete it then but not yet."
    )
    archived_at: datetime | None
    archive_reason: str
    created_at: datetime
    updated_at: datetime


class EventPage(CursorResponse):
    items: list[EventResponse]


class ParticipantCreate(Strict):
    member_id: uuid.UUID
    group: c.PrimaryGroupValue = Field(
        description=f"{PrimaryGroup.GRAD_LEADER.value} needs a member who is linked to a graduate record."
    )
    rsvp: c.RsvpValue = Rsvp.NOT_CONTACTED


class ParticipantUpdate(Changes):
    group: c.PrimaryGroupValue = optional()
    rsvp: c.RsvpValue = optional()
    attendance: c.AttendanceValue = optional()


class ParticipantResponse(Strict):
    id: uuid.UUID
    version: int
    event_id: uuid.UUID
    member_id: uuid.UUID
    member_name: str
    group: c.PrimaryGroupValue
    rsvp: c.RsvpValue
    attendance: c.AttendanceValue = Field(description="For a retreat, what its days add up to.")


class ParticipantPage(CursorResponse):
    items: list[ParticipantResponse]


class LogisticsCreate(Strict):
    category: c.LogisticsCategoryValue = LogisticsCategory.OTHER
    label: c.Label
    required_quantity: c.Count | None = None
    unit: c.Unit = ""
    responsible_id: uuid.UUID | None = None


class LogisticsUpdate(Changes):
    category: c.LogisticsCategoryValue = optional()
    label: c.Label = optional()
    required_quantity: c.Count | None = None
    confirmed_quantity: c.Count | None = None
    unit: c.Unit = optional()
    responsible_id: uuid.UUID | None = None
    state: c.LogisticsStateValue = optional()


class LogisticsResponse(Strict):
    id: uuid.UUID
    version: int
    event_id: uuid.UUID
    category: c.LogisticsCategoryValue
    label: str
    required_quantity: int | None
    confirmed_quantity: int | None
    unit: str
    responsible_id: uuid.UUID | None
    responsible_name: str
    state: c.LogisticsStateValue


class LogisticsPage(CursorResponse):
    items: list[LogisticsResponse]


class SchoolOptionQuery(CursorQuery):
    search: c.SearchText = ""


class SchoolOptionResponse(Strict):
    id: uuid.UUID
    name: str


class SchoolOptionPage(CursorResponse):
    items: list[SchoolOptionResponse]

from __future__ import annotations

import uuid
import zoneinfo
from datetime import date, datetime, time
from typing import Annotated, ClassVar, Self

from pydantic import AfterValidator, AwareDatetime, Field, StrictInt, StringConstraints, model_validator

from apps.identity.api.schemas import CursorQuery, Strict
from apps.missions.domain.programme import MAX_RETREAT_DAYS, AssignmentStatus, EventPhase, EventType, RetreatDayState
from apps.platform.api.changes import Changes


def _known_zone(value: str) -> str:
    if value and value not in zoneinfo.available_timezones():
        raise ValueError("Use an IANA time zone name, such as Africa/Nairobi.")
    return value


def _without_offset(value: time) -> time:
    if value.tzinfo is not None:
        raise ValueError("Give the local time without an offset; the event's time zone supplies it.")
    return value


def _plausible(value: datetime) -> datetime:
    if not 2000 <= value.year < 2100:
        raise ValueError("Use a date between 2000 and 2099.")
    return value


SessionTime = Annotated[AwareDatetime, AfterValidator(_plausible)]
EventTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Edition = Annotated[str, StringConstraints(strip_whitespace=True, max_length=24)]
Venue = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
TimeZone = Annotated[str, StringConstraints(strip_whitespace=True, max_length=64), AfterValidator(_known_zone)]
LocalTime = Annotated[time, AfterValidator(_without_offset)]
OccurrenceCode = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=2, max_length=32, pattern=r"^[A-Za-z0-9][A-Za-z0-9-]*$")
]
CycleLabel = Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)]
SessionTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Objective = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


class EventQuery(CursorQuery):
    type: EventType | None = None
    phase: EventPhase | None = None
    archived: bool = False


class _EventFields(Strict):
    title: EventTitle
    edition: Edition = ""
    owner_id: uuid.UUID | None = None
    local_date: date | None = None
    local_time: LocalTime | None = None
    timezone: TimeZone = ""
    venue: Venue = ""

    @model_validator(mode="after")
    def _time_has_zone(self) -> Self:
        if self.local_time is not None and not self.timezone:
            raise ValueError("Give the time zone of the local time.")
        return self


class EventCreate(_EventFields):
    type: EventType


class EventUpdate(Changes):
    CLEARABLE: ClassVar[frozenset[str]] = frozenset({"owner_id", "local_date", "local_time"})

    title: EventTitle | None = None
    edition: Edition | None = None
    phase: EventPhase | None = None
    owner_id: uuid.UUID | None = None
    local_date: date | None = None
    local_time: LocalTime | None = None
    timezone: TimeZone | None = None
    venue: Venue | None = None


class EventArchive(Strict):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class EventResponse(Strict):
    id: uuid.UUID
    version: int
    type: EventType
    title: str
    edition: str
    phase: EventPhase
    owner_id: uuid.UUID | None
    local_date: date | None
    local_time: time | None
    timezone: str
    venue: str
    archived_at: datetime | None
    archive_reason: str
    created_at: datetime
    updated_at: datetime


class EventListResponse(Strict):
    items: list[EventResponse]
    next_cursor: str | None


class MissionCreate(_EventFields):
    occurrence_code: OccurrenceCode
    cycle_label: CycleLabel = ""
    planned_arrival: date | None = None
    planned_departure: date | None = None
    us_liaison_id: uuid.UUID | None = None
    kenya_coordinator_id: uuid.UUID | None = None


class MissionUpdate(Changes):
    CLEARABLE: ClassVar[frozenset[str]] = frozenset(
        {"planned_arrival", "planned_departure", "us_liaison_id", "kenya_coordinator_id"}
    )

    cycle_label: CycleLabel | None = None
    planned_arrival: date | None = None
    planned_departure: date | None = None
    us_liaison_id: uuid.UUID | None = None
    kenya_coordinator_id: uuid.UUID | None = None


class MissionResponse(Strict):
    """The trip's own details and version. Change its title, phase or venue through ``event``."""

    id: uuid.UUID
    version: int
    occurrence_code: str
    cycle_label: str
    planned_arrival: date | None
    planned_departure: date | None
    us_liaison_id: uuid.UUID | None
    kenya_coordinator_id: uuid.UUID | None
    programme_revision: int
    event: EventResponse
    created_at: datetime
    updated_at: datetime


class MissionListResponse(Strict):
    items: list[MissionResponse]
    next_cursor: str | None


class RetreatDayCreate(Strict):
    day_number: StrictInt = Field(ge=1, le=MAX_RETREAT_DAYS)
    local_date: date | None = None
    venue: Venue = ""


class RetreatDayUpdate(Changes):
    CLEARABLE: ClassVar[frozenset[str]] = frozenset({"local_date"})

    local_date: date | None = None
    venue: Venue | None = None
    state: RetreatDayState | None = None


class RetreatDayResponse(Strict):
    id: uuid.UUID
    version: int
    event_id: uuid.UUID
    day_number: int
    local_date: date | None
    venue: str
    state: RetreatDayState
    created_at: datetime
    updated_at: datetime


class RetreatDayListResponse(Strict):
    items: list[RetreatDayResponse]


class RetreatSessionCreate(Strict):
    title: SessionTitle
    objective: Objective = ""
    starts_at: SessionTime | None = None
    ends_at: SessionTime | None = None


class RetreatSessionUpdate(Changes):
    CLEARABLE: ClassVar[frozenset[str]] = frozenset({"starts_at", "ends_at"})

    title: SessionTitle | None = None
    objective: Objective | None = None
    starts_at: SessionTime | None = None
    ends_at: SessionTime | None = None


class RetreatSessionResponse(Strict):
    id: uuid.UUID
    version: int
    event_id: uuid.UUID
    day_id: uuid.UUID
    title: str
    objective: str
    starts_at: datetime | None
    ends_at: datetime | None
    created_at: datetime
    updated_at: datetime


class RetreatSessionListResponse(Strict):
    items: list[RetreatSessionResponse]


class FacilitatorAssign(Strict):
    facilitator_id: uuid.UUID


class FacilitatorAssignmentResponse(Strict):
    id: uuid.UUID
    version: int
    session_id: uuid.UUID
    facilitator_id: uuid.UUID
    status: AssignmentStatus
    created_at: datetime
    updated_at: datetime


class FacilitatorAssignmentListResponse(Strict):
    items: list[FacilitatorAssignmentResponse]

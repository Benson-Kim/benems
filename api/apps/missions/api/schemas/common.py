"""Field types the programme schemas share."""

from __future__ import annotations

from datetime import time
from enum import StrEnum
from typing import Annotated

from pydantic import AfterValidator, AwareDatetime, Field, StringConstraints, WithJsonSchema

from apps.identity.api.endpoints import text
from apps.missions.domain import enums as e
from apps.missions.domain import rules


def _listed(enum: type[StrEnum]) -> WithJsonSchema:
    """Documents the values in place, so an enum of another module with the same name is never mixed up with it."""
    return WithJsonSchema({"type": "string", "enum": [item.value for item in enum]})


EventTypeValue = Annotated[e.EventType, _listed(e.EventType)]
EventPhaseValue = Annotated[e.EventPhase, _listed(e.EventPhase)]
PhaseCommandValue = Annotated[e.PhaseCommand, _listed(e.PhaseCommand)]
PrimaryGroupValue = Annotated[e.PrimaryGroup, _listed(e.PrimaryGroup)]
RsvpValue = Annotated[e.Rsvp, _listed(e.Rsvp)]
AttendanceValue = Annotated[e.Attendance, _listed(e.Attendance)]
SchoolConfirmationValue = Annotated[e.SchoolConfirmation, _listed(e.SchoolConfirmation)]
RetreatDayStateValue = Annotated[e.RetreatDayState, _listed(e.RetreatDayState)]
SessionStateValue = Annotated[e.SessionState, _listed(e.SessionState)]
VolunteerRoleValue = Annotated[e.VolunteerRole, _listed(e.VolunteerRole)]
AssignmentStatusValue = Annotated[e.AssignmentStatus, _listed(e.AssignmentStatus)]
LogisticsCategoryValue = Annotated[e.LogisticsCategory, _listed(e.LogisticsCategory)]
LogisticsStateValue = Annotated[e.LogisticsState, _listed(e.LogisticsState)]
ApprovalCategoryValue = Annotated[e.ApprovalCategory, _listed(e.ApprovalCategory)]
ApprovalOutcomeValue = Annotated[e.ApprovalOutcome, _listed(e.ApprovalOutcome)]
ScheduleSubjectValue = Annotated[e.ScheduleSubject, _listed(e.ScheduleSubject)]
ScheduleFieldValue = Annotated[e.ScheduleField, _listed(e.ScheduleField)]
ReadinessValue = Annotated[e.Readiness, _listed(e.Readiness)]
GateValue = Annotated[e.Gate, _listed(e.Gate)]


def _on_the_minute(value: time) -> time:
    if value.tzinfo is not None:
        raise ValueError("Send a local time without a time zone.")
    return value.replace(second=0, microsecond=0)


LocalTime = Annotated[time, AfterValidator(_on_the_minute)]
Title = Annotated[str, text(rules.MAX_TITLE, required=True)]
Edition = Annotated[str, text(64)]
Venue = Annotated[str, text(rules.MAX_VENUE)]
Outcome = Annotated[str, text(rules.MAX_OUTCOME)]
Objective = Annotated[str, text(rules.MAX_OBJECTIVE)]
Label = Annotated[str, text(rules.MAX_LABEL, required=True)]
Unit = Annotated[str, text(32)]
TimeZoneName = Annotated[str, text(64, required=True)]
SearchText = Annotated[str, text(100)]
Purpose = Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=300)]
OccurrenceCode = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=24, pattern=rf"^{rules.OCCURRENCE_CODE}$")
]
# A dash or nothing at all where the reference is missing would hide a mistake, so an empty one is empty.
RosterReference = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=16, pattern=rf"^({rules.ROSTER_REFERENCE})?$")
]
ConfirmationReference = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ./-]*$|^$")
]
Count = Annotated[int, Field(ge=0, le=rules.MAX_COUNT)]
BufferMinutes = Annotated[int, Field(ge=0, le=rules.MAX_BUFFER_MINUTES)]
Instant = AwareDatetime

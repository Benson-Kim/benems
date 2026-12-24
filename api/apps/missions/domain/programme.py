"""Event types, phases and the free time a facilitator keeps between two sessions."""

from __future__ import annotations

from datetime import timedelta
from enum import StrEnum

from apps.platform.domain.errors import ConflictError

# The database applies the same gap through missions_facilitator_buffer(); a test keeps the two equal.
FACILITATOR_BUFFER = timedelta(minutes=30)
MAX_RETREAT_DAYS = 3
# One day holds a working timetable, not an archive, so its sessions and people are read whole.
MAX_SESSIONS_PER_DAY = 50


class EventType(StrEnum):
    MISSION_TRIP = "MISSION_TRIP"
    SCHOOL_VISIT = "SCHOOL_VISIT"
    RETREAT = "RETREAT"
    GND = "GND"
    GRADUATE_CHARITY = "GRADUATE_CHARITY"
    HARAMBEE = "HARAMBEE"
    OTHER = "OTHER"


class EventPhase(StrEnum):
    DRAFT = "DRAFT"
    PLANNED = "PLANNED"
    CONFIRMED = "CONFIRMED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class RetreatDayState(StrEnum):
    PLANNED = "PLANNED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class AssignmentStatus(StrEnum):
    ACTIVE = "ACTIVE"
    RELEASED = "RELEASED"


def assert_phase_change(current: EventPhase, target: EventPhase) -> None:
    if current == target:
        return
    if current == EventPhase.COMPLETED:
        raise ConflictError("A completed event cannot change phase.")
    if current == EventPhase.CANCELLED and target in {EventPhase.IN_PROGRESS, EventPhase.COMPLETED}:
        raise ConflictError("Move a cancelled event back to draft or planned before running or completing it.")


def assert_day_change(current: RetreatDayState, target: RetreatDayState) -> None:
    if current != target and current == RetreatDayState.COMPLETED:
        raise ConflictError("A completed retreat day cannot change state.")

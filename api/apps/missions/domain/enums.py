"""The words the programme is described in, stored and sent exactly as written here."""

from __future__ import annotations

from enum import StrEnum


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


class PhaseCommand(StrEnum):
    PLAN = "PLAN"
    CONFIRM = "CONFIRM"
    START = "START"
    COMPLETE = "COMPLETE"
    CANCEL = "CANCEL"
    REOPEN = "REOPEN"


class PrimaryGroup(StrEnum):
    US_BOARD = "US_BOARD"
    GRAD_LEADER = "GRAD_LEADER"
    GRADUATE_ATTENDEE = "GRADUATE_ATTENDEE"
    OTHER_ADULT = "OTHER_ADULT"


class Rsvp(StrEnum):
    NOT_CONTACTED = "NOT_CONTACTED"
    INVITED = "INVITED"
    CONFIRMED = "CONFIRMED"
    DECLINED = "DECLINED"
    UNKNOWN = "UNKNOWN"


class Attendance(StrEnum):
    NOT_RECORDED = "NOT_RECORDED"
    ATTENDED = "ATTENDED"
    ABSENT = "ABSENT"
    EXCUSED = "EXCUSED"


class SchoolConfirmation(StrEnum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    DECLINED = "DECLINED"


class RetreatDayState(StrEnum):
    PLANNED = "PLANNED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class SessionState(StrEnum):
    PLANNED = "PLANNED"
    CANCELLED = "CANCELLED"


class VolunteerRole(StrEnum):
    TRIP_MEMBER = "TRIP_MEMBER"
    FACILITATOR = "FACILITATOR"
    DRIVER = "DRIVER"
    COORDINATOR = "COORDINATOR"
    SUPPORT = "SUPPORT"


class AssignmentStatus(StrEnum):
    PROPOSED = "PROPOSED"
    CONFIRMED = "CONFIRMED"
    RELEASED = "RELEASED"


class LogisticsCategory(StrEnum):
    TRANSPORT = "TRANSPORT"
    VENUE = "VENUE"
    MEALS = "MEALS"
    MATERIALS = "MATERIALS"
    OTHER = "OTHER"


class LogisticsState(StrEnum):
    DRAFT = "DRAFT"
    REQUESTED = "REQUESTED"
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"


class ApprovalCategory(StrEnum):
    OPERATIONS = "OPERATIONS"
    SCHOOL_PERMISSION = "SCHOOL_PERMISSION"
    SAFEGUARDING = "SAFEGUARDING"


class ApprovalOutcome(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"


class ScheduleSubject(StrEnum):
    """What a line of the schedule history is about."""

    EVENT = "EVENT"
    RETREAT_DAY = "RETREAT_DAY"
    RETREAT_SESSION = "RETREAT_SESSION"


class ScheduleField(StrEnum):
    STARTS_ON = "STARTS_ON"
    ENDS_ON = "ENDS_ON"
    LOCAL_DATE = "LOCAL_DATE"
    START_TIME = "START_TIME"
    END_TIME = "END_TIME"
    PHASE = "PHASE"


class ReminderKind(StrEnum):
    ARRIVAL = "ARRIVAL"
    SCHOOL_VISIT = "SCHOOL_VISIT"
    RETREAT = "RETREAT"


class ReminderStatus(StrEnum):
    PENDING = "PENDING"
    QUEUED = "QUEUED"
    SUPPRESSED = "SUPPRESSED"


class Readiness(StrEnum):
    READY = "READY"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    BLOCKED = "BLOCKED"
    CANCELLED = "CANCELLED"


class Gate(StrEnum):
    """A condition that must hold before a plan is confirmed or run."""

    DATES_MISSING = "DATES_MISSING"
    RETREAT_MISSING = "RETREAT_MISSING"
    RETREAT_DAYS_NOT_CONSECUTIVE = "RETREAT_DAYS_NOT_CONSECUTIVE"
    OUTSIDE_TRIP = "OUTSIDE_TRIP"
    SESSIONS_MISSING = "SESSIONS_MISSING"
    VISIT_NOT_CONFIRMED = "VISIT_NOT_CONFIRMED"
    OPERATIONS_APPROVAL = "OPERATIONS_APPROVAL"
    SCHOOL_PERMISSION_APPROVAL = "SCHOOL_PERMISSION_APPROVAL"
    SAFEGUARDING_APPROVAL = "SAFEGUARDING_APPROVAL"

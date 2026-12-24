"""The fixed values of members, duties and tasks, spelled as the API and the database store them."""

from __future__ import annotations

from enum import StrEnum


class TeamVolunteerRole(StrEnum):
    CASE_OWNER = "Case Owner"
    MENTOR = "Mentor"
    TUTOR = "Tutor"


class TeamMemberStatus(StrEnum):
    ACTIVE = "Active"
    ON_LEAVE = "On Leave"
    INACTIVE = "Inactive"


class DutyType(StrEnum):
    LEADERSHIP = "LEADERSHIP"
    PSS = "PSS"
    MENTORING = "MENTORING"
    SCHOOL_COMMUNICATION = "SCHOOL_COMMUNICATION"
    ENGAGEMENT = "ENGAGEMENT"
    WEBSITE = "WEBSITE"
    RETREAT_FACILITATOR = "RETREAT_FACILITATOR"
    TRANSPORT = "TRANSPORT"


class DutyScopeType(StrEnum):
    ORGANIZATION = "ORGANIZATION"
    EVENT = "EVENT"
    SCHOOL = "SCHOOL"


class DutyPeriod(StrEnum):
    UPCOMING = "UPCOMING"
    CURRENT = "CURRENT"
    PAST = "PAST"


class TaskState(StrEnum):
    TODO = "TODO"
    IN_PROGRESS = "IN_PROGRESS"
    BLOCKED = "BLOCKED"
    DONE = "DONE"
    CANCELLED = "CANCELLED"


class TaskCommand(StrEnum):
    START = "START"
    BLOCK = "BLOCK"
    COMPLETE = "COMPLETE"
    CANCEL = "CANCEL"
    REOPEN = "REOPEN"


class TaskChangeKind(StrEnum):
    CREATED = "CREATED"
    ASSIGNED = "ASSIGNED"
    TRANSITION = "TRANSITION"

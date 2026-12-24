"""Beneficiary vocabulary shared by the models, services and API."""

from __future__ import annotations

from enum import StrEnum

from apps.identity.domain.roles import Role


class BeneficiaryStage(StrEnum):
    SECONDARY = "Secondary student"
    COLLEGE = "College student"
    GRADUATE = "Graduate"


class BeneficiaryStatus(StrEnum):
    ACTIVE = "Active"
    ON_HOLD = "On Hold"
    NEEDS_FOLLOW_UP = "Needs Follow-up"
    GRADUATED_SECONDARY = "Graduated Secondary"
    AWAITING_PLACEMENT = "Awaiting Placement"
    TRANSFERRED = "Transferred"
    INACTIVE = "Inactive"


class NoteAudience(StrEnum):
    SCHOOL_STAFF = "school_staff"
    ALL_STAFF = "all_staff"
    PRIVATE = "private"


class ObservationAudience(StrEnum):
    TEACHERS = "teachers"
    STAFF = "staff"
    GUARDIAN = "guardian"


class ObservationTone(StrEnum):
    POSITIVE = "positive"
    NEEDS_ATTENTION = "needs-attention"
    NEUTRAL = "neutral"


def choices(values: type[StrEnum]) -> list[tuple[str, str]]:
    return [(item.value, item.value) for item in values]


def values_of(values: type[StrEnum]) -> list[str]:
    return [item.value for item in values]


# Who reads a note or observation besides its author; stewards also archive what others wrote. The row-level
# security policies hold the same lists.
STEWARD_ROLES = frozenset({Role.SYSTEM_ADMIN, Role.LEADERSHIP_COORDINATOR, Role.RECORDS_STEWARD})
PROGRAMME_ROLES = frozenset(
    {
        Role.SYSTEM_ADMIN,
        Role.LEADERSHIP_COORDINATOR,
        Role.RECORDS_STEWARD,
        Role.SCHOLARSHIP_COORDINATOR,
        Role.SCHOLARSHIP_REVIEWER,
        Role.SCHOLARSHIP_APPROVER,
        Role.MENTOR_SURVEY_COORDINATOR,
        Role.SAFEGUARDING_FOCAL_POINT,
    }
)
NOTE_READERS = {
    NoteAudience.SCHOOL_STAFF: PROGRAMME_ROLES | {Role.SCHOOL_LIAISON},
    NoteAudience.ALL_STAFF: PROGRAMME_ROLES,
    NoteAudience.PRIVATE: STEWARD_ROLES,
}
OBSERVATION_READERS = {
    ObservationAudience.TEACHERS: PROGRAMME_ROLES | {Role.SCHOOL_LIAISON},
    ObservationAudience.GUARDIAN: PROGRAMME_ROLES | {Role.SCHOOL_LIAISON},
    ObservationAudience.STAFF: PROGRAMME_ROLES,
}

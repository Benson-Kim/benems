"""Roles, scopes and sensitivity tiers: plain values shared by the policy evaluator, models and API."""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    """The 21 roles, stored by display name to match ui/src/lib/roleDefinitions.ts."""

    LEADERSHIP_COORDINATOR = "Leadership coordinator"
    RECORDS_STEWARD = "Records steward"
    SCHOLARSHIP_COORDINATOR = "Scholarship coordinator"
    SCHOLARSHIP_REVIEWER = "Scholarship reviewer"
    SCHOLARSHIP_APPROVER = "Scholarship approver"
    SCHOOL_LIAISON = "School liaison"
    EVENT_COORDINATOR = "Event coordinator"
    MENTOR_SURVEY_COORDINATOR = "Mentor or survey coordinator"
    CONTENT_EDITOR = "Content editor"
    CONTENT_APPROVER = "Content approver"
    ACCESS_ADMINISTRATOR = "Access administrator"
    TECHNICAL_OPERATOR = "Technical operator"
    MISSION_COORDINATOR = "Mission coordinator"
    US_BOARD_LIAISON = "US board liaison"
    RETREAT_COORDINATOR = "Retreat coordinator"
    GRADUATE_FACILITATOR = "Selected graduate facilitator"
    SAFEGUARDING_FOCAL_POINT = "Safeguarding focal point"
    SYSTEM_ADMIN = "System Admin"
    MISSION_TEAM_MEMBER = "Mission team member"
    SCHOOL_REPRESENTATIVE = "School representative"
    GRADUATE = "Graduate"


class ScopeType(StrEnum):
    ORGANIZATION = "ORGANIZATION"
    EVENT = "EVENT"
    SCHOOL = "SCHOOL"
    RETREAT_DAY = "RETREAT_DAY"
    RETREAT_SESSION = "RETREAT_SESSION"
    GRADUATE = "GRADUATE"
    COMMITTEE = "COMMITTEE"
    DONOR_PARTNER = "DONOR_PARTNER"


class SensitivityTier(StrEnum):
    STANDARD = "standard"
    RESTRICTED = "restricted"
    SAFEGUARDING = "safeguarding"


SCOPE_LABELS = {
    ScopeType.ORGANIZATION: "Organization",
    ScopeType.EVENT: "Event",
    ScopeType.SCHOOL: "School",
    ScopeType.RETREAT_DAY: "Retreat day",
    ScopeType.RETREAT_SESSION: "Retreat session",
    ScopeType.GRADUATE: "Graduate",
    ScopeType.COMMITTEE: "Committee",
    ScopeType.DONOR_PARTNER: "Donor partner",
}
TIER_LABELS = {
    SensitivityTier.STANDARD: "Standard",
    SensitivityTier.RESTRICTED: "Restricted",
    SensitivityTier.SAFEGUARDING: "Safeguarding",
}
# A retreat day or session belongs to one event; its grants name that event so the client can open it.
RETREAT_SCOPES = frozenset({ScopeType.RETREAT_DAY, ScopeType.RETREAT_SESSION})
# A grant on one of these names a registered scope by id: a retreat needs its event, and two people, committees or
# partners can share a name.
REGISTERED_ONLY_SCOPES = RETREAT_SCOPES | {ScopeType.GRADUATE, ScopeType.COMMITTEE, ScopeType.DONOR_PARTNER}
TIER_RANK = {SensitivityTier.STANDARD: 0, SensitivityTier.RESTRICTED: 1, SensitivityTier.SAFEGUARDING: 2}

# Holders act for one school or as one graduate, never across the organization.
ORGANIZATION_SCOPE_FORBIDDEN_ROLES = frozenset({Role.GRADUATE, Role.SCHOOL_REPRESENTATIVE})
# Holding any of these puts a session on the privileged (shorter) limits; only a System Admin assigns them.
PRIVILEGED_ROLES = frozenset(
    {Role.SYSTEM_ADMIN, Role.ACCESS_ADMINISTRATOR, Role.TECHNICAL_OPERATOR, Role.SAFEGUARDING_FOCAL_POINT}
)

# Holding any of these clears safeguarding records without a separate safeguarding grant.
SAFEGUARDING_CLEARED_ROLES = frozenset({Role.SAFEGUARDING_FOCAL_POINT})


def clearance_to_assign(role: Role, tier: SensitivityTier, has_safeguarding_grant: bool) -> SensitivityTier:
    """The clearance an approver needs to give this access: nobody hands out more than they hold."""
    if has_safeguarding_grant or role in SAFEGUARDING_CLEARED_ROLES:
        return SensitivityTier.SAFEGUARDING
    return tier


ROLE_CHOICES = [(role.value, role.value) for role in Role]
SCOPE_CHOICES = [(scope.value, SCOPE_LABELS[scope]) for scope in ScopeType]
TIER_CHOICES = [(tier.value, TIER_LABELS[tier]) for tier in SensitivityTier]

"""Roles, scopes and sensitivity tiers: plain values shared by the policy evaluator, models and API."""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    """Every role, stored by display name to match ui/src/lib/roleDefinitions.ts."""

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
    FINANCE_OFFICER = "Finance officer"
    FINANCE_APPROVER = "Finance approver"
    COMMITTEE_MEMBER = "Committee member"
    COMMITTEE_OBSERVER = "Committee observer"
    EXTERNAL_GUEST = "External guest"
    # Acts for one graduate until that person is an adult and has consented for themselves.
    GUARDIAN_PROXY = "Guardian proxy"
    # Sees figures and milestones of what one donor funds, and never a record about a person.
    DONOR_PARTNER = "Donor partner"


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
# A grant on one of these may also reach what belongs to it: an event's retreats, a committee's working groups.
EXTENDABLE_SCOPES = frozenset({ScopeType.EVENT, ScopeType.COMMITTEE})
TIER_RANK = {SensitivityTier.STANDARD: 0, SensitivityTier.RESTRICTED: 1, SensitivityTier.SAFEGUARDING: 2}

# Holders act for one school, one graduate, one committee or one donor, never across the organization.
ORGANIZATION_SCOPE_FORBIDDEN_ROLES = frozenset(
    {
        Role.GRADUATE,
        Role.SCHOOL_REPRESENTATIVE,
        Role.EXTERNAL_GUEST,
        Role.COMMITTEE_OBSERVER,
        Role.GUARDIAN_PROXY,
        Role.DONOR_PARTNER,
    }
)
# Roles that mean nothing outside one kind of scope.
ROLE_SCOPES = {Role.DONOR_PARTNER: ScopeType.DONOR_PARTNER}
# Access for people outside the organization, which always ends by itself.
TIME_BOXED_ROLES = frozenset({Role.EXTERNAL_GUEST, Role.GRADUATE_FACILITATOR})
MAX_TIME_BOXED_DAYS = 90
# Holding only these does not make someone a member of staff.
EXTERNAL_ROLES = frozenset(
    {
        Role.GRADUATE,
        Role.GRADUATE_FACILITATOR,
        Role.SCHOOL_REPRESENTATIVE,
        Role.EXTERNAL_GUEST,
        Role.GUARDIAN_PROXY,
        Role.DONOR_PARTNER,
    }
)
# Holding any of these puts a session on the privileged (shorter) limits; only a System Admin assigns them.
PRIVILEGED_ROLES = frozenset(
    {Role.SYSTEM_ADMIN, Role.ACCESS_ADMINISTRATOR, Role.TECHNICAL_OPERATOR, Role.SAFEGUARDING_FOCAL_POINT}
)

# Holding any of these clears safeguarding records without a separate safeguarding grant.
SAFEGUARDING_CLEARED_ROLES = frozenset({Role.SAFEGUARDING_FOCAL_POINT})


def why_not_in_scope(role: Role, scope_type: ScopeType) -> str | None:
    """Why this role cannot be given over this kind of scope, or None."""
    if scope_type == ScopeType.ORGANIZATION and role in ORGANIZATION_SCOPE_FORBIDDEN_ROLES:
        return f"The {role.value} role cannot have organization-wide scope."
    only = ROLE_SCOPES.get(role)
    if only is not None and scope_type != only:
        return f"The {role.value} role is given for one {SCOPE_LABELS[only].lower()} only."
    return None


class DirectoryVisibility(StrEnum):
    STANDARD = "standard"
    RESTRICTED = "restricted"


class SafeguardingClearance(StrEnum):
    """What a safeguarding appointment may be used for: the focal point role, or clearance added to another role."""

    FOCAL_POINT = "focal_point"
    ADDED_CLEARANCE = "added_clearance"


def safeguarding_clearance(role: Role, has_safeguarding_grant: bool) -> SafeguardingClearance | None:
    """The appointment this access needs, or None when it opens no safeguarding records."""
    if role in SAFEGUARDING_CLEARED_ROLES:
        return SafeguardingClearance.FOCAL_POINT
    return SafeguardingClearance.ADDED_CLEARANCE if has_safeguarding_grant else None


def clearance_to_assign(role: Role, tier: SensitivityTier, has_safeguarding_grant: bool) -> SensitivityTier:
    """The clearance an approver needs to give this access: nobody hands out more than they hold."""
    if has_safeguarding_grant or role in SAFEGUARDING_CLEARED_ROLES:
        return SensitivityTier.SAFEGUARDING
    return tier


ROLE_CHOICES = [(role.value, role.value) for role in Role]
SCOPE_CHOICES = [(scope.value, SCOPE_LABELS[scope]) for scope in ScopeType]
TIER_CHOICES = [(tier.value, TIER_LABELS[tier]) for tier in SensitivityTier]

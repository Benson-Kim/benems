"""What committees and guests can be given a view of, and for how long."""

from __future__ import annotations

from enum import StrEnum

MAX_LINK_DAYS = 180
MAX_GUEST_DAYS = 90
# How long a beneficiary is left alone after a contact.
CONTACT_COOLDOWN_DAYS = 14
MAX_LOAD_CHECK = 200
# Below this, a count of contacts says something about one person.
MIN_LOAD_CHECK = 5


class ResourceType(StrEnum):
    COMMITTEE_MOTION = "committee_motion"
    SCHOOL_ACTIVITY_WINDOW = "school_activity_window"
    FINANCE_BUDGET = "finance_budget"
    # Reserved: no committee owns one yet, so none can be shared.
    FINANCE_DONOR_GRANT = "finance_donor_grant"


class PinnableType(StrEnum):
    """What a guest may be shown. Money is never in here: a guest belongs to no committee that answers for it."""

    COMMITTEE_MOTION = ResourceType.COMMITTEE_MOTION.value
    SCHOOL_ACTIVITY_WINDOW = ResourceType.SCHOOL_ACTIVITY_WINDOW.value


class AccessMode(StrEnum):
    READ = "read"
    WRITE = "write"


class LinkKind(StrEnum):
    RESOURCE = "resource"
    # A recorded agreement to talk; it opens no record of either committee.
    JOINT_CHANNEL = "joint_channel"


class LinkStatus(StrEnum):
    PROPOSED = "proposed"
    SOURCE_APPROVED = "source_approved"
    ACTIVE = "active"
    REVOKED = "revoked"


class WindowState(StrEnum):
    PLANNED = "planned"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"


class ContactChannel(StrEnum):
    VISIT = "visit"
    CALL = "call"
    MESSAGE = "message"
    EVENT = "event"

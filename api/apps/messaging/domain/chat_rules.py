"""Plain values and limits of encrypted chat, shared by its models, services and API."""

from __future__ import annotations

from datetime import timedelta
from enum import StrEnum

P256_POINT = 65
DIGEST = 32
GROUP_ID = 32
MIN_WIRE = 64
MAX_WIRE = 262_144
MAX_GROUP_INFO = 524_288
# Carries the same description of the room, and a secret for each device it lets in.
MAX_WELCOME = 2 * MAX_WIRE
# The most bytes that a page of messages carries, unless its first message alone is larger.
MAX_PAGE_BYTES = 1_048_576
MAX_ACTIVE_DEVICES = 5
MAX_LINKED_ATTACHMENTS = 10
# Browsers show no longer text, because a report of it would be refused here
MAX_TEXT = 10_000
MAX_PARTICIPANTS = 200

KEY_PACKAGE_LIFE = timedelta(days=30)
MAX_STORED_KEY_PACKAGES = 100
# The last ones of a device, kept for safeguarding staff, administrators and the owner's other devices.
RESERVED_KEY_PACKAGES = 2
CLAIMS_PER_HOUR = 5

MAX_ATTACHMENT = 16 * 1024 * 1024
# What the cipher adds to each file.
CIPHER_TAG = 16
MAX_STORED_ATTACHMENT = MAX_ATTACHMENT + CIPHER_TAG
TOKEN_SECONDS = 60
# An uploaded file no message mentions is removed after this.
UNSENT_ATTACHMENT_LIFE = timedelta(hours=24)

ORDINARY_DAYS = 365
LONG_DAYS = 3 * 365


class RoomKind(StrEnum):
    DIRECT = "direct"
    GRADUATE_SUPPORT = "graduate_support"
    SAFEGUARDED_BENEFICIARY = "safeguarded_beneficiary"
    COMMITTEE = "committee"
    STAKEHOLDER = "stakeholder"


ABOUT_A_BENEFICIARY = frozenset({RoomKind.GRADUATE_SUPPORT, RoomKind.SAFEGUARDED_BENEFICIARY})
KEPT_DAYS = {kind: LONG_DAYS if kind in ABOUT_A_BENEFICIARY else ORDINARY_DAYS for kind in RoomKind}


class Capacity(StrEnum):
    """What someone is in a room for."""

    MEMBER = "member"
    BENEFICIARY = "beneficiary"
    GUARDIAN = "guardian"
    # An adult vetted for safeguarding who is there to watch over a minor.
    SUPERVISOR = "supervisor"


class EnvelopeKind(StrEnum):
    COMMIT = "commit"
    APPLICATION = "application"


class RemovalReason(StrEnum):
    LEFT = "left"
    REMOVED = "removed"
    ACCESS_ENDED = "access_ended"
    DEVICE_REVOKED = "device_revoked"


class MinorPolicy(StrEnum):
    GUARDIAN_ONLY = "guardian_only"
    TWO_ADULT_FRANKED = "two_adult_franked_e2ee"
    TWO_ADULT_AUDITED = "two_adult_server_audited"


class KdfProfile(StrEnum):
    """Closed on purpose: neither side may choose weaker settings for turning a code into a key."""

    RECOVERY_CODE = "recovery_code_hkdf_v1"
    ARGON2ID = "argon2id_v1_19mib_t2_p1"


class KeyEvent(StrEnum):
    DEVICE_ENROLLED = "device_enrolled"
    DEVICE_VOUCHED = "device_vouched"
    DEVICE_REVOKED = "device_revoked"


class AttachmentStatus(StrEnum):
    AWAITING_UPLOAD = "awaiting_upload"
    UPLOADING = "uploading"
    STORED = "stored"
    REMOVED = "removed"


class ReportKind(StrEnum):
    MESSAGE = "message"
    NARRATIVE_ONLY = "narrative_only"


class ReportStatus(StrEnum):
    OPEN = "open"
    UNDER_REVIEW = "under_review"
    CLOSED = "closed"


class ScanVerdict(StrEnum):
    PENDING = "pending_av_scan"
    CLEAN = "clean"
    INFECTED = "infected"
    # The bytes do not match what the reported message says it carried.
    MISMATCH = "manifest_mismatch"
    MISSING = "missing"
    # The checks stopped halfway every time they were tried.
    UNCHECKED = "could_not_check"

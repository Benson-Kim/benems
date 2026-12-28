from __future__ import annotations

import re
import secrets
from enum import StrEnum

CODE_PREFIX = "DNR-"
CODE_PATTERN = r"^DNR-[0-9A-Z]{6}$"
# Without letters and digits that are read for one another.
_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"
_CODE_LENGTH = 6
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
_LONG_NUMBER = re.compile(r"(?:\d[\s().-]?){7,}")


class PartnerKind(StrEnum):
    INDIVIDUAL = "individual"
    FOUNDATION = "foundation"
    INSTITUTIONAL = "institutional"


class ProgrammeKind(StrEnum):
    FUND_POOL = "fund_pool"
    SCHOLARSHIP_CYCLE = "scholarship_cycle"
    PROGRAMME_EVENT = "programme_event"


class SnapshotStatus(StrEnum):
    DRAFT = "draft"
    PUBLISHED = "published"
    DISCARDED = "discarded"


def new_partner_code() -> str:
    return CODE_PREFIX + "".join(secrets.choice(_ALPHABET) for _ in range(_CODE_LENGTH))


def holds_contact_details(text: str) -> bool:
    """An email address, or a number long enough to be a phone or identity number."""
    return bool(_EMAIL.search(text) or _LONG_NUMBER.search(text))

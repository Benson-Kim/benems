"""Names for legal holds that say nothing about where a hold came from.

A hold for a safeguarding case and one for a court order look alike in an error, a restore control or a copy of
the database: each carries a keyed digest in place of its origin and the record behind it.
"""

from __future__ import annotations

import hashlib
import hmac

from django.conf import settings

MANUAL = "manual"
STATUTORY_AWARD = "statutory_award"
SAFEGUARDING = "safeguarding"
ORIGINS = (MANUAL, STATUTORY_AWARD, SAFEGUARDING)

_KEY_PURPOSE = b"benems.legal-hold.key.v1"
_ORIGIN_PURPOSE = "benems.legal-hold.origin.v1"


def _digest(text: str) -> str:
    # The oldest secret, so that adding a newer one leaves the names of standing holds as they are.
    key = hmac.new(settings.SOURCE_KEY_DIGEST_KEYS[-1].encode("ascii"), _KEY_PURPOSE, hashlib.sha256).digest()
    return hmac.new(key, text.encode("utf-8"), hashlib.sha256).hexdigest()


def hold_scope_key(origin: str, ref_id: str = "") -> str:
    """One hold may stand for a person under each key. ``ref_id`` is the record the hold belongs to."""
    if origin not in ORIGINS:
        raise ValueError(f"Unknown origin of a legal hold: {origin!r}")
    return _digest(f"{origin}:{ref_id}")


def manual_hold_key() -> str:
    return hold_scope_key(MANUAL)


def origin_tag(origin: str) -> str:
    """The origin as a restore control carries it."""
    return _digest(f"{_ORIGIN_PURPOSE}:{origin}")


def origin_of(tag: str) -> str:
    """An unreadable tag counts as safeguarding, the origin the fewest people may see."""
    return next((origin for origin in ORIGINS if hmac.compare_digest(origin_tag(origin), tag)), SAFEGUARDING)

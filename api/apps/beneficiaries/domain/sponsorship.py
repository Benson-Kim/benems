"""What an adult may let one sponsor know about them, and for how long."""

from __future__ import annotations

from datetime import timedelta
from enum import StrEnum

# A sponsor asks again at least once a year.
LONGEST_CONSENT = timedelta(days=366)


class SponsorshipConsentAction(StrEnum):
    GRANTED = "GRANTED"
    REVOKED = "REVOKED"


class ShareField(StrEnum):
    """Each names one part of a sponsorship card. Nothing else about a person ever reaches a sponsor."""

    FIRST_NAME = "first_name"
    PROGRAMME_STAGE = "programme_stage"
    NARRATIVE = "narrative"

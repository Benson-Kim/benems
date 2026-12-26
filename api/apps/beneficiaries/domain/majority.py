"""When a beneficiary becomes an adult, and what they are asked once they are.

The database answers the same question in ``app_beneficiary_is_minor``. Both count anyone whose age is not certain as
a minor.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum

AGE_OF_MAJORITY = 18
EARLIEST_BIRTH_YEAR = 1950
LATEST_BIRTH_YEAR = 2100


class GuardianConsentStatus(StrEnum):
    NOT_APPLICABLE = "not_applicable"
    PENDING = "pending"
    VERIFIED = "verified"
    WITHDRAWN = "withdrawn"
    EXPIRED = "expired"


class MajorityStatus(StrEnum):
    PENDING_VERIFICATION = "pending_verification"
    VERIFIED_ELIGIBLE = "verified_eligible"
    PORTAL_INVITED = "portal_invited"
    ADULT_CONSENT_PENDING = "adult_consent_pending"
    COMPLETED = "completed"


# How far each step is from the first. A merge never replaces a later one with an earlier one.
PROGRESS = {status: step for step, status in enumerate(MajorityStatus)}
# From here on someone outside the organization was told, so the birth details behind it stay as they are.
ANNOUNCED = frozenset({MajorityStatus.PORTAL_INVITED, MajorityStatus.ADULT_CONSENT_PENDING, MajorityStatus.COMPLETED})


class ConsentPurpose(StrEnum):
    PROGRAMME_RECORDS = "programme_records"
    PROGRAMME_CONTACT = "programme_contact"
    PUBLIC_STORIES = "public_stories"


class ConsentAction(StrEnum):
    GRANTED = "granted"
    DECLINED = "declined"
    WITHDRAWN = "withdrawn"


# Nobody can use the portal while the organization may not keep their record.
REQUIRED_PURPOSES = frozenset({ConsentPurpose.PROGRAMME_RECORDS})
# The wording people agree to. Changing the wording needs a new code, so each answer says what it was given to.
CONSENT_POLICY_VERSION = "adult-consent-1"


def adult_from(date_of_birth: date | None, birth_year: int | None) -> date | None:
    """The first day the person is certainly an adult. A year alone counts from the year after they turn eighteen."""
    if date_of_birth is not None:
        year = date_of_birth.year + AGE_OF_MAJORITY
        try:
            return date_of_birth.replace(year=year)
        except ValueError:
            # Born on 29 February.
            return date(year, 3, 1)
    if birth_year is not None:
        return date(birth_year + AGE_OF_MAJORITY + 1, 1, 1)
    return None


def is_adult(date_of_birth: date | None, birth_year: int | None, today: date) -> bool:
    since = adult_from(date_of_birth, birth_year)
    return since is not None and since <= today

"""What a change to a beneficiary's record means for their move to adulthood: a new birth date undoes the confirmation
of the old one, and another account has to answer for itself."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from typing import cast

from django.utils import timezone

from apps.beneficiaries.domain.majority import ANNOUNCED, EARLIEST_BIRTH_YEAR, MajorityStatus
from apps.beneficiaries.models import Beneficiary, MajorityTransitionCase
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

BIRTH_DETAILS = ("date_of_birth", "birth_year")


def birth_details(date_of_birth: date | None, birth_year: int | None, now: datetime) -> dict[str, date | int | None]:
    today = timezone.localdate(now)
    if date_of_birth is not None:
        if birth_year not in (None, date_of_birth.year):
            raise ValidationError("The year of birth does not match the date of birth.")
        birth_year = date_of_birth.year
    if birth_year is not None and birth_year < EARLIEST_BIRTH_YEAR:
        raise ValidationError(f"The year of birth must be {EARLIEST_BIRTH_YEAR} or later.")
    if (date_of_birth is not None and date_of_birth > today) or (birth_year is not None and birth_year > today.year):
        raise ValidationError("A date of birth cannot be in the future.")
    return {"date_of_birth": date_of_birth, "birth_year": birth_year}


def change_birth_details(beneficiary: Beneficiary, sent: Mapping[str, object], now: datetime) -> tuple[str, ...]:
    """Apply what was sent to a record the caller has locked, and name what changed. The caller saves it as the
    system, because nobody else may change these."""
    day = cast("date | None", sent.get("date_of_birth", beneficiary.date_of_birth))
    if "birth_year" in sent:
        year = cast("int | None", sent["birth_year"])
    else:
        year = day.year if day is not None else beneficiary.birth_year
    changed = beneficiary.apply(birth_details(day, year, now))
    if not changed:
        return ()
    _reopen(beneficiary, now)
    unverified = {"dob_verified_at": None, "dob_verified_by": None, "attained_majority_at": None}
    return (*changed, *beneficiary.apply(unverified))


def follow_account(beneficiary: Beneficiary, now: datetime) -> None:
    """Only the account linked to the record may answer for it. Call after the link changed, holding the record."""
    with rls_transaction(SYSTEM_CONTEXT):
        case = MajorityTransitionCase.objects.select_for_update().filter(beneficiary=beneficiary).first()
        if case is None or case.status in (MajorityStatus.PENDING_VERIFICATION, MajorityStatus.COMPLETED):
            return
        case.adult_user = beneficiary.user
        case.status = MajorityStatus.ADULT_CONSENT_PENDING if beneficiary.user_id else MajorityStatus.VERIFIED_ELIGIBLE
        case.save_revision(("adult_user", "status"), now)


def _reopen(beneficiary: Beneficiary, now: datetime) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        case = MajorityTransitionCase.objects.select_for_update().filter(beneficiary=beneficiary).first()
        if case is None or case.status == MajorityStatus.PENDING_VERIFICATION:
            return
        if case.status in ANNOUNCED:
            raise ConflictError("This person was already invited as an adult, so their date of birth is settled.")
        case.status = MajorityStatus.PENDING_VERIFICATION
        case.verified_by = None
        case.verified_at = None
        case.save_revision(("status", "verified_by", "verified_at"), now)

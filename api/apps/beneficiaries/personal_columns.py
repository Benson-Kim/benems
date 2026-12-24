"""The personal data this app keeps."""

from __future__ import annotations

from apps.beneficiaries.models import (
    Beneficiary,
    BeneficiaryMergeRequest,
    BeneficiaryObservation,
    BeneficiaryStatusHistory,
    FamilyMember,
    FamilyNote,
)
from apps.beneficiaries.services.personal_data import Sensitivity, register_personal_columns

PERSONAL, SENSITIVE = Sensitivity.PERSONAL, Sensitivity.SENSITIVE


def register() -> None:
    register_personal_columns(
        Beneficiary,
        {
            "kh_code": PERSONAL,
            "full_name": PERSONAL,
            "level": PERSONAL,
            "county": PERSONAL,
            "case_owner": PERSONAL,
            "last_contact_on": PERSONAL,
            "archive_reason": SENSITIVE,
        },
    )
    register_personal_columns(BeneficiaryStatusHistory, {"note": SENSITIVE}, append_only=True, sealed=("note",))
    register_personal_columns(
        FamilyMember,
        {
            "full_name": PERSONAL,
            "relationship": PERSONAL,
            "occupation": PERSONAL,
            "education_level": PERSONAL,
            "gender": PERSONAL,
            "marital_status": SENSITIVE,
            "employment_status": SENSITIVE,
            "monthly_income": SENSITIVE,
            "date_of_birth": SENSITIVE,
            "id_number": SENSITIVE,
            "phone": SENSITIVE,
            "email": SENSITIVE,
            "notes": SENSITIVE,
            "archive_reason": SENSITIVE,
        },
    )
    register_personal_columns(FamilyNote, {"body": SENSITIVE, "archive_reason": SENSITIVE})
    register_personal_columns(
        BeneficiaryObservation, {"title": SENSITIVE, "description": SENSITIVE, "archive_reason": SENSITIVE}
    )
    register_personal_columns(BeneficiaryMergeRequest, {"reason": SENSITIVE, "decision_note": SENSITIVE})

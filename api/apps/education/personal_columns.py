"""The personal data this app keeps."""

from __future__ import annotations

from apps.beneficiaries.services.personal_data import Sensitivity, register_personal_columns
from apps.education.models import (
    AcademicRecord,
    GraduateProfile,
    SurveyStaffNote,
    SurveySubmission,
    TranscriptStaffNote,
    TranscriptSubmission,
)

PERSONAL, SENSITIVE = Sensitivity.PERSONAL, Sensitivity.SENSITIVE


def register() -> None:
    register_personal_columns(
        AcademicRecord,
        {
            "level": PERSONAL,
            "average_grade": PERSONAL,
            "grade_label": PERSONAL,
            "grade_points": PERSONAL,
            "position": PERSONAL,
            "notes": SENSITIVE,
            "change_reason": SENSITIVE,
        },
        append_only=True,
        sealed=("notes", "change_reason"),
    )
    register_personal_columns(
        GraduateProfile, {"kcse_year": PERSONAL, "enrolments": PERSONAL, "follow_up_reason": SENSITIVE}
    )
    register_personal_columns(SurveySubmission, {"answers": SENSITIVE})
    register_personal_columns(SurveyStaffNote, {"body": SENSITIVE})
    register_personal_columns(
        TranscriptSubmission, {"institution": PERSONAL, "file_name": PERSONAL, "return_reason": SENSITIVE}
    )
    register_personal_columns(TranscriptStaffNote, {"body": SENSITIVE})

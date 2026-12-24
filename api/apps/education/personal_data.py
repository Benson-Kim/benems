from __future__ import annotations

from apps.beneficiaries.personal_data import SEALED, named_by_id_alone
from apps.beneficiaries.services.sealed_text import SUBJECT_KIND
from apps.education.models import (
    GraduateProfile,
    SurveyStaffNote,
    SurveySubmission,
    TranscriptStaffNote,
    TranscriptSubmission,
)
from apps.platform.records import NEXT_REVISION
from apps.platform.services.personal_data import ERASED_TEXT, PersonalData, erased_if_set, registry

_MARKS = "Results in a row that can never change and that names nobody"
_FORM = "Says which form was sent and when, not what it said"

named_by_id_alone(SurveySubmission, TranscriptSubmission)
registry.declare(
    PersonalData(
        "education.AcademicRecord",
        keep={
            "academic_year": _MARKS,
            "term": _MARKS,
            "level": _MARKS,
            "recorded_on": _MARKS,
            "average_grade": _MARKS,
            "grade_label": _MARKS,
            "notes": SEALED,
            "change_reason": SEALED,
        },
    ),
    PersonalData(
        "education.GraduateProfile",
        rows={SUBJECT_KIND: lambda subject: GraduateProfile.objects.filter(beneficiary_id=subject.subject_id)},
        erase={
            "kcse_year": None,
            "enrolments": lambda profile: [],
            "follow_up_reason": erased_if_set("follow_up_reason"),
            **NEXT_REVISION,
        },
    ),
    PersonalData(
        "education.SurveySubmission",
        rows={SUBJECT_KIND: lambda subject: SurveySubmission.objects.filter(beneficiary_id=subject.subject_id)},
        erase={"answers": lambda survey: {}, **NEXT_REVISION},
        keep={"instrument_id": _FORM, "assigned_on": _FORM, "due_on": _FORM},
    ),
    PersonalData(
        "education.SurveyStaffNote",
        rows={SUBJECT_KIND: lambda subject: SurveyStaffNote.objects.filter(survey__beneficiary_id=subject.subject_id)},
        erase={"body": ERASED_TEXT},
    ),
    PersonalData(
        "education.TranscriptSubmission",
        rows={SUBJECT_KIND: lambda subject: TranscriptSubmission.objects.filter(beneficiary_id=subject.subject_id)},
        erase={
            "institution": ERASED_TEXT,
            "file_name": ERASED_TEXT,
            "return_reason": erased_if_set("return_reason"),
            **NEXT_REVISION,
        },
        keep={"file_type": _FORM, "uploaded_on": _FORM},
    ),
    PersonalData(
        "education.TranscriptStaffNote",
        rows={
            SUBJECT_KIND: lambda subject: TranscriptStaffNote.objects.filter(
                transcript__beneficiary_id=subject.subject_id
            )
        },
        erase={"body": ERASED_TEXT},
    ),
)

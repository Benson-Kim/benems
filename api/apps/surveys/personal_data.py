from __future__ import annotations

from apps.beneficiaries.personal_data import SEALED, named_by_id_alone
from apps.beneficiaries.services.sealed_text import SUBJECT_KIND
from apps.platform.services.personal_data import ERASED_TEXT, PersonalData, registry
from apps.surveys.models import SurveyAssignment, SurveyDraft, SurveyStaffNote, SurveySubmission

_FORM = "What a survey asks, written for everyone who answers it"
_TERMS = "When a campaign ran, the same for everyone it went to"
_DAY = "Says when a survey was sent, not what it said"
_NOBODY = "Belongs to nobody who can be found: the row names no person, account or assignment"

# An assignment names the graduate it is for in page addresses and stored replies.
named_by_id_alone(SurveyAssignment, SurveySubmission)
registry.declare(
    PersonalData("surveys.QuestionBankItem", keep={"name": _FORM, "kind": _FORM, "archive_reason": _FORM}),
    PersonalData("surveys.QuestionBankItemVersion", keep={"question": _FORM}),
    PersonalData("surveys.SurveyInstrument", keep={"code": _FORM, "title": _FORM}),
    PersonalData("surveys.SurveyInstrumentVersion", keep={"title": _FORM, "definition": _FORM}),
    PersonalData("surveys.SurveyCampaign", keep={"title": _FORM, "closes_on": _TERMS}),
    PersonalData("surveys.SurveyAssignment", keep={"completed_on": _DAY}),
    PersonalData(
        "surveys.SurveyDraft",
        rows={SUBJECT_KIND: lambda subject: SurveyDraft.objects.filter(beneficiary_id=subject.subject_id)},
        delete_rows=True,
    ),
    PersonalData(
        "surveys.SurveySubmission",
        rows={SUBJECT_KIND: lambda subject: SurveySubmission.objects.filter(beneficiary_id=subject.subject_id)},
        erase={"structured_answers_json": lambda submission: {}},
        keep={"sealed_text_answers_json": SEALED, "mode": _FORM},
    ),
    PersonalData("surveys.SurveyDocumentLink", keep={"question_id": _FORM}),
    PersonalData(
        "surveys.SurveyStaffNote",
        rows={
            SUBJECT_KIND: lambda subject: SurveyStaffNote.objects.filter(submission__beneficiary_id=subject.subject_id)
        },
        erase={"body": ERASED_TEXT},
    ),
    PersonalData(
        "surveys.SurveyAnonymousResponse",
        keep={
            "mode": _FORM,
            "bucket_date": _TERMS,
            "structured_answers_json": _NOBODY,
            "scrubbed_text_answers_json": _NOBODY,
        },
    ),
)

from __future__ import annotations

from datetime import date
from typing import Any

from django.http import JsonResponse

from apps.identity.api.endpoints import versioned_response
from apps.identity.domain.roles import ScopeType
from apps.surveys.api import schemas as s
from apps.surveys.domain.enums import CampaignMode, CampaignStatus, SurveyAssignmentStatus, VersionStatus
from apps.surveys.models import (
    QuestionBankItemVersion,
    ScopedRow,
    SurveyAssignment,
    SurveyInstrumentVersion,
    SurveyStaffNote,
    SurveySubmission,
)
from apps.surveys.services.campaigns import Campaign
from apps.surveys.services.definitions import DEFINITION, QUESTION
from apps.surveys.services.instruments import Instrument
from apps.surveys.services.portal import OwnSurvey
from apps.surveys.services.question_bank import BankItem
from apps.surveys.services.results import Results
from apps.surveys.services.submissions import Submission


def _scope(row: ScopedRow) -> dict[str, Any]:
    return {"scope_type": ScopeType(row.scope_type), "scope_id": row.scope_id}


def bank_item(found: BankItem) -> s.QuestionBankItemResponse:
    row = found.item
    return s.QuestionBankItemResponse(
        **_scope(row),
        id=row.pk,
        version=row.version,
        name=row.name,
        kind=row.kind,
        latest_number=row.latest_number,
        latest_version_id=found.latest.pk,
        question=QUESTION.validate_python(found.latest.question),
        archived_at=row.archived_at,
        archive_reason=row.archive_reason,
        updated_at=row.updated_at,
    )


def bank_item_response(found: BankItem, status: int = 200) -> JsonResponse:
    return versioned_response(bank_item(found), found.item.version, status)


def bank_version(row: QuestionBankItemVersion) -> s.QuestionBankVersionResponse:
    return s.QuestionBankVersionResponse(
        id=row.pk, number=row.number, question=QUESTION.validate_python(row.question), created_at=row.created_at
    )


def _version_fields(row: SurveyInstrumentVersion) -> dict[str, Any]:
    return {
        "id": row.pk,
        "template_version": row.template_version,
        "status": VersionStatus(row.status),
        "title": row.title,
        "question_count": row.question_count,
        "created_at": row.created_at,
        "published_at": row.published_at,
        "retired_at": row.retired_at,
    }


def survey_version(row: SurveyInstrumentVersion) -> s.SurveyVersionResponse:
    return s.SurveyVersionResponse(
        **_version_fields(row),
        instrument_id=row.instrument_id,
        definition=DEFINITION.validate_python(row.definition),
    )


def instrument(found: Instrument) -> s.SurveyInstrumentResponse:
    row = found.row
    return s.SurveyInstrumentResponse(
        **_scope(row),
        id=row.pk,
        version=row.version,
        code=row.code,
        title=row.title,
        versions=[s.SurveyVersionSummary(**_version_fields(version)) for version in found.versions],
        updated_at=row.updated_at,
    )


def instrument_response(found: Instrument, status: int = 200) -> JsonResponse:
    return versioned_response(instrument(found), found.row.version, status)


def campaign(found: Campaign) -> s.SurveyCampaignResponse:
    row = found.row
    return s.SurveyCampaignResponse(
        **_scope(row),
        id=row.pk,
        version=row.version,
        title=row.title,
        instrument_id=row.instrument_id,
        instrument_code=found.instrument_code,
        template_version=row.template_version,
        mode=CampaignMode(row.mode),
        status=CampaignStatus(row.status),
        min_k_anonymity=row.min_k_anonymity,
        allows_free_text=row.allows_free_text,
        opens_at=row.opens_at,
        closes_on=row.closes_on,
        closed_at=row.closed_at,
        eligible_count=row.eligible_count,
        submitted_count=found.submitted,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def campaign_response(found: Campaign, status: int = 200) -> JsonResponse:
    return versioned_response(campaign(found), found.row.version, status)


def results(found: Results) -> s.SurveyResults:
    return s.SurveyResults(
        campaign_id=found.campaign.pk,
        submitted_count=found.submitted,
        min_k_anonymity=found.campaign.min_k_anonymity,
        questions=[
            s.SurveyQuestionResult(
                question_id=item.question.id,
                label=item.question.label,
                kind=item.question.kind,
                answered=item.answered,
                mean=item.mean,
                cells=[
                    s.SurveyResultCell(
                        option_id=cell.option_id,
                        label=cell.label,
                        row_id=cell.row_id,
                        row_label=cell.row_label,
                        count=cell.count,
                    )
                    for cell in item.cells
                ],
            )
            for item in found.questions
        ],
    )


def _answer_set_fields(row: SurveySubmission) -> dict[str, Any]:
    return {
        "id": row.pk,
        "campaign_id": row.campaign_id,
        "beneficiary_id": row.beneficiary_id,
        "kh_code": row.beneficiary.kh_code,
        "full_name": row.beneficiary.full_name,
        "submitted_at": row.submitted_at,
    }


def answer_set_summary(row: SurveySubmission) -> s.SurveyAnswerSetSummary:
    return s.SurveyAnswerSetSummary(**_answer_set_fields(row))


def answer_set(found: Submission) -> s.SurveyAnswerSetResponse:
    return s.SurveyAnswerSetResponse(
        **_answer_set_fields(found.row),
        definition=found.definition,
        answers={**found.row.structured_answers_json, **found.text},
        files=[
            s.SurveyAnswerFile(
                question_id=link.question_id, document_id=link.document_id, file_name=link.document.file_name
            )
            for link in found.files
        ],
    )


def remark(row: SurveyStaffNote) -> s.SurveyRemarkResponse:
    return s.SurveyRemarkResponse(id=row.pk, body=row.body, author_id=row.author_id, created_at=row.created_at)


def _own_fields(row: SurveyAssignment, today: date) -> dict[str, Any]:
    return {
        "id": row.pk,
        "version": row.version,
        "title": row.campaign.title,
        "mode": CampaignMode(row.mode),
        "status": SurveyAssignmentStatus(row.status),
        "takes_answers": row.status == SurveyAssignmentStatus.ASSIGNED.value and row.campaign.takes_answers(today),
        "closes_on": row.campaign.closes_on,
        "completed_on": row.completed_on,
    }


def own_summary(row: SurveyAssignment, today: date) -> s.PortalSurveySummary:
    return s.PortalSurveySummary(**_own_fields(row, today))


def own_survey_response(found: OwnSurvey, today: date) -> JsonResponse:
    payload = s.PortalSurveyResponse(
        **_own_fields(found.assignment, today), today=today, definition=found.definition, answers=found.answers
    )
    return versioned_response(payload, found.assignment.version)

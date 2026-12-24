from __future__ import annotations

import uuid
from typing import Any

from django.http import HttpRequest, JsonResponse

from apps.education.api import schemas as s
from apps.education.api.views.staff_notes import staff_note
from apps.education.domain.instruments import INSTRUMENTS, Instrument, instrument
from apps.education.models import SurveyStatus, SurveySubmission
from apps.education.services import submissions
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import disclose, reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match

TAG = "surveys"


def _questions(chosen: Instrument) -> list[s.QuestionResponse]:
    return [s.QuestionResponse(id=item.id, text=item.text, kind=item.kind) for item in chosen.questions]


def _own_survey_fields(row: SurveySubmission) -> dict[str, Any]:
    chosen = instrument(row.instrument_id, row.instrument_version)
    return {
        "id": row.id,
        "version": row.version,
        "instrument_id": row.instrument_id,
        "instrument_version": row.instrument_version,
        "title": chosen.title,
        "questions": _questions(chosen),
        "status": SurveyStatus(row.status),
        "assigned_on": row.assigned_on,
        "due_on": row.due_on,
        "answers": row.answers,
        "submitted_at": row.submitted_at,
    }


def _survey(row: SurveySubmission) -> s.SurveyResponse:
    return s.SurveyResponse(
        **_own_survey_fields(row), beneficiary_id=row.beneficiary_id, assigned_by_id=row.assigned_by_id
    )


@reads(
    Action.SURVEY_VIEW,
    EndpointSpec("listSurveyInstruments", "The questionnaires that can be assigned.", TAG, s.InstrumentList),
    sensitive=False,
)
def list_instruments(request: HttpRequest) -> JsonResponse:
    return respond(
        s.InstrumentList(
            items=[
                s.InstrumentResponse(id=item.id, version=item.version, title=item.title, questions=_questions(item))
                for item in INSTRUMENTS
            ]
        )
    )


@reads(
    Action.SURVEY_VIEW,
    EndpointSpec(
        "listSurveys",
        "Surveys in your schools, newest first.",
        TAG,
        s.SurveyPage,
        query=s.SurveyQuery,
        errors=(404,),
    ),
)
def list_surveys(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.SurveyQuery)
    page = submissions.list_surveys(
        current_user(request),
        beneficiary_id=query.beneficiary_id,
        status=query.status,
        cursor=query.cursor,
        limit=query.limit,
    )
    disclose(request, "survey", [row.pk for row in page.items])
    return respond(s.SurveyPage(items=[_survey(row) for row in page.items], next_cursor=page.next_cursor))


def _read(request: HttpRequest, survey_id: uuid.UUID, /) -> JsonResponse:
    row = submissions.get_survey(current_user(request), survey_id)
    disclose(request, "survey", [row.pk])
    return versioned_response(_survey(row), row.version)


@writes(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "assignSurvey",
        "Ask a graduate to answer the latest version of a questionnaire.",
        TAG,
        s.SurveyResponse,
        status=201,
        request=s.SurveyAssign,
        errors=(404, 409),
    ),
    recall=_read,
)
def assign_survey(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.SurveyAssign)
    row = submissions.assign_survey(current_user(request), body.beneficiary_id, body.instrument_id, due_on=body.due_on)
    return versioned_response(_survey(row), row.version, 201)


@reads(
    Action.SURVEY_VIEW,
    EndpointSpec("getSurvey", "One survey and its answers.", TAG, s.SurveyResponse, errors=(404,)),
    etag=True,
)
def get_survey(request: HttpRequest, survey_id: uuid.UUID) -> JsonResponse:
    return _read(request, survey_id)


@reads(
    Action.SURVEY_VIEW,
    EndpointSpec(
        "listSurveyNotes",
        "Staff remarks about a survey, newest first. Graduates never see them.",
        TAG,
        s.StaffNotePage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_survey_notes(request: HttpRequest, survey_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = submissions.list_survey_notes(current_user(request), survey_id, cursor=query.cursor, limit=query.limit)
    disclose(request, "survey_note", [row.pk for row in page.items])
    return respond(s.StaffNotePage(items=[staff_note(row) for row in page.items], next_cursor=page.next_cursor))


def _read_note(request: HttpRequest, note_id: uuid.UUID, /, survey_id: uuid.UUID) -> JsonResponse:
    note = submissions.get_survey_note(current_user(request), survey_id, note_id)
    disclose(request, "survey_note", [note.pk])
    return respond(staff_note(note))


@writes(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "addSurveyNote",
        "Add a staff remark about a survey.",
        TAG,
        s.StaffNoteResponse,
        status=201,
        request=s.StaffNoteCreate,
        errors=(404, 409),
    ),
    recall=_read_note,
)
def add_survey_note(request: HttpRequest, survey_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.StaffNoteCreate).body
    note = submissions.add_survey_note(current_user(request), survey_id, body)
    return respond(staff_note(note), 201)


@reads(
    Action.PORTAL_SURVEY_SUBMIT,
    EndpointSpec(
        "listOwnSurveys",
        "The signed-in graduate's surveys, newest first.",
        TAG,
        s.OwnSurveyPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_own_surveys(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = submissions.list_own_surveys(current_user(request), cursor=query.cursor, limit=query.limit)
    disclose(request, "survey", [row.pk for row in page.items])
    items = [s.OwnSurveyResponse(**_own_survey_fields(row)) for row in page.items]
    return respond(s.OwnSurveyPage(items=items, next_cursor=page.next_cursor))


def _respond_own(row: SurveySubmission) -> JsonResponse:
    return versioned_response(s.OwnSurveyResponse(**_own_survey_fields(row)), row.version)


def _read_own(request: HttpRequest, _: uuid.UUID, /, survey_id: uuid.UUID) -> JsonResponse:
    row = submissions.get_own_survey(current_user(request), survey_id)
    disclose(request, "survey", [row.pk])
    return _respond_own(row)


@writes(
    Action.PORTAL_SURVEY_SUBMIT,
    EndpointSpec(
        "submitOwnSurvey",
        "Send the answers to a survey. They cannot be changed afterwards.",
        TAG,
        s.OwnSurveyResponse,
        request=s.SurveyAnswers,
        errors=(404, 409),
    ),
    recall=_read_own,
    versioned=True,
)
def submit_own_survey(request: HttpRequest, survey_id: uuid.UUID) -> JsonResponse:
    answers = parse_body(request, s.SurveyAnswers).answers
    row = submissions.submit_own_survey(current_user(request), survey_id, if_match(request), answers)
    return _respond_own(row)

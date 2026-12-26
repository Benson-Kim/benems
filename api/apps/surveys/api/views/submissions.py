from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import disclose, reads, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery
from apps.identity.domain.policy import Action
from apps.surveys.api import presenters as show
from apps.surveys.api import schemas as s
from apps.surveys.api.common import CAMPAIGN_TAG, WRITES
from apps.surveys.services import submissions


@reads(
    Action.SURVEY_VIEW,
    EndpointSpec(
        "getSurveyAnswerSet",
        "What one graduate answered, with the questions as they were asked.",
        CAMPAIGN_TAG,
        s.SurveyAnswerSetResponse,
        errors=(404,),
    ),
)
def get_submission(request: HttpRequest, submission_id: uuid.UUID) -> JsonResponse:
    found = submissions.get_submission(current_user(request), submission_id, now=timezone.now())
    disclose(request, submissions.SUBMISSION, [submission_id])
    return respond(show.answer_set(found))


@reads(
    Action.SURVEY_VIEW,
    EndpointSpec(
        "listSurveyRemarks",
        "Staff remarks on one graduate's answers, newest first.",
        CAMPAIGN_TAG,
        s.SurveyRemarkPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_notes(request: HttpRequest, submission_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = submissions.list_notes(
        current_user(request), submission_id, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    disclose(request, submissions.SUBMISSION, [submission_id])
    return respond(s.SurveyRemarkPage(items=[show.remark(row) for row in page.items], next_cursor=page.next_cursor))


def _note_again(request: HttpRequest, note_id: uuid.UUID, /, *, submission_id: uuid.UUID) -> JsonResponse:
    note = submissions.get_note(current_user(request), submission_id, note_id, now=timezone.now())
    disclose(request, submissions.SUBMISSION, [submission_id])
    return respond(show.remark(note))


@writes(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "addSurveyRemark",
        "Add a staff remark, which the graduate never sees.",
        CAMPAIGN_TAG,
        s.SurveyRemarkResponse,
        status=201,
        request=s.SurveyRemarkCreate,
        errors=(404,),
    ),
    recall=_note_again,
    limit=WRITES,
)
def add_note(request: HttpRequest, submission_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.SurveyRemarkCreate).body
    note = submissions.add_note(current_user(request), submission_id, body, now=timezone.now())
    return respond(show.remark(note), 201)

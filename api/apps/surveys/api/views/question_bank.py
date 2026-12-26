from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import ArchiveRequest, reads, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery, EmptyRequest
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match
from apps.surveys.api import presenters as show
from apps.surveys.api import schemas as s
from apps.surveys.api.common import BUILDER_TAG, WRITES
from apps.surveys.services import question_bank


def _again(request: HttpRequest, item_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return show.bank_item_response(question_bank.get_item(current_user(request), item_id, now=timezone.now()))


@reads(
    Action.SURVEY_VIEW,
    EndpointSpec(
        "listQuestionBank",
        "Questions kept for use in many surveys, by name.",
        BUILDER_TAG,
        s.QuestionBankPage,
        query=s.QuestionBankQuery,
    ),
    sensitive=False,
)
def list_items(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.QuestionBankQuery)
    page = question_bank.list_items(
        current_user(request),
        kind=query.kind,
        archived=query.archived,
        cursor=query.cursor,
        limit=query.limit,
        now=timezone.now(),
    )
    return respond(s.QuestionBankPage(items=[show.bank_item(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "createQuestionBankItem",
        "Keep a question for use in many surveys.",
        BUILDER_TAG,
        s.QuestionBankItemResponse,
        status=201,
        request=s.QuestionBankCreate,
    ),
    recall=_again,
    limit=WRITES,
    sensitive=False,
)
def create_item(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.QuestionBankCreate)
    found = question_bank.create_item(
        current_user(request), name=body.name, question=body.question, scope=body.scope, now=timezone.now()
    )
    return show.bank_item_response(found, 201)


@reads(
    Action.SURVEY_VIEW,
    EndpointSpec(
        "getQuestionBankItem",
        "One question and its newest wording.",
        BUILDER_TAG,
        s.QuestionBankItemResponse,
        errors=(404,),
    ),
    etag=True,
    sensitive=False,
)
def get_item(request: HttpRequest, item_id: uuid.UUID) -> JsonResponse:
    return _again(request, item_id)


@writes(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "renameQuestionBankItem",
        "Change the name a question is found by.",
        BUILDER_TAG,
        s.QuestionBankItemResponse,
        request=s.QuestionBankRename,
        errors=(404,),
    ),
    recall=_again,
    versioned=True,
    limit=WRITES,
    sensitive=False,
)
def rename_item(request: HttpRequest, item_id: uuid.UUID) -> JsonResponse:
    name = parse_body(request, s.QuestionBankRename).name
    found = question_bank.rename_item(
        current_user(request), item_id, name, expected=if_match(request), now=timezone.now()
    )
    return show.bank_item_response(found)


@reads(
    Action.SURVEY_VIEW,
    EndpointSpec(
        "listQuestionBankVersions",
        "Every wording of a question, newest first.",
        BUILDER_TAG,
        s.QuestionBankVersionPage,
        query=CursorQuery,
        errors=(404,),
    ),
    sensitive=False,
)
def list_versions(request: HttpRequest, item_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = question_bank.list_versions(
        current_user(request), item_id, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    return respond(
        s.QuestionBankVersionPage(items=[show.bank_version(row) for row in page.items], next_cursor=page.next_cursor)
    )


@writes(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "rewordQuestionBankItem",
        "Add a new wording of a question. Surveys that used an earlier one keep it.",
        BUILDER_TAG,
        s.QuestionBankItemResponse,
        status=201,
        request=s.QuestionBankReword,
        errors=(404,),
    ),
    recall=_again,
    versioned=True,
    limit=WRITES,
    sensitive=False,
)
def reword_item(request: HttpRequest, item_id: uuid.UUID) -> JsonResponse:
    question = parse_body(request, s.QuestionBankReword).question
    found = question_bank.reword_item(
        current_user(request), item_id, question, expected=if_match(request), now=timezone.now()
    )
    return show.bank_item_response(found, 201)


@writes(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "archiveQuestionBankItem",
        "Stop offering a question. Surveys that used it keep it.",
        BUILDER_TAG,
        s.QuestionBankItemResponse,
        request=ArchiveRequest,
        errors=(404,),
    ),
    recall=_again,
    versioned=True,
    limit=WRITES,
    sensitive=False,
)
def archive_item(request: HttpRequest, item_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, ArchiveRequest).reason
    found = question_bank.archive_item(
        current_user(request), item_id, reason, expected=if_match(request), now=timezone.now()
    )
    return show.bank_item_response(found)


@writes(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "restoreQuestionBankItem",
        "Offer an archived question again.",
        BUILDER_TAG,
        s.QuestionBankItemResponse,
        request=EmptyRequest,
        errors=(404,),
    ),
    recall=_again,
    versioned=True,
    limit=WRITES,
    sensitive=False,
)
def restore_item(request: HttpRequest, item_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    found = question_bank.restore_item(current_user(request), item_id, expected=if_match(request), now=timezone.now())
    return show.bank_item_response(found)

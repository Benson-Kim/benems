from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import current_user, rate_limited, require_authenticated, require_policy
from apps.identity.api.endpoints import reads, writes
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery, EmptyRequest
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match
from apps.surveys.api import presenters as show
from apps.surveys.api import schemas as s
from apps.surveys.api.common import BUILDER_TAG, CHECKS, WRITES
from apps.surveys.services import instruments
from apps.surveys.services.figures import current_figures


def _again(request: HttpRequest, instrument_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return show.instrument_response(
        instruments.get_instrument(current_user(request), instrument_id, now=timezone.now())
    )


@reads(
    Action.SURVEY_VIEW,
    EndpointSpec(
        "listSurveyTemplates",
        "Surveys and their versions, by title.",
        BUILDER_TAG,
        s.SurveyInstrumentPage,
        query=CursorQuery,
    ),
    sensitive=False,
)
def list_instruments(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = instruments.list_instruments(
        current_user(request), cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    return respond(
        s.SurveyInstrumentPage(items=[show.instrument(row) for row in page.items], next_cursor=page.next_cursor)
    )


@writes(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "createSurveyTemplate",
        "Start a survey, as a draft of its first version.",
        BUILDER_TAG,
        s.SurveyInstrumentResponse,
        status=201,
        request=s.SurveyInstrumentCreate,
        errors=(422,),
    ),
    recall=_again,
    limit=WRITES,
    sensitive=False,
)
def create_instrument(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.SurveyInstrumentCreate)
    found = instruments.create_instrument(
        current_user(request), code=body.code, scope=body.scope, definition=body.definition, now=timezone.now()
    )
    return show.instrument_response(found, 201)


@reads(
    Action.SURVEY_VIEW,
    EndpointSpec(
        "getSurveyTemplate", "One survey and its versions.", BUILDER_TAG, s.SurveyInstrumentResponse, errors=(404,)
    ),
    etag=True,
    sensitive=False,
)
def get_instrument(request: HttpRequest, instrument_id: uuid.UUID) -> JsonResponse:
    return _again(request, instrument_id)


@reads(
    Action.SURVEY_VIEW,
    EndpointSpec(
        "getSurveyTemplateVersion",
        "One version of a survey, with its questions and conditions.",
        BUILDER_TAG,
        s.SurveyVersionResponse,
        errors=(404,),
    ),
    sensitive=False,
)
def get_version(request: HttpRequest, instrument_id: uuid.UUID, version_id: uuid.UUID) -> JsonResponse:
    row = instruments.get_version(current_user(request), instrument_id, version_id, now=timezone.now())
    return respond(show.survey_version(row))


@writes(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "saveSurveyDraft",
        "Save a survey's draft. After a version is published, this starts the next one.",
        BUILDER_TAG,
        s.SurveyInstrumentResponse,
        request=s.SurveyDefinitionBody,
        errors=(404, 422),
    ),
    recall=_again,
    versioned=True,
    limit=WRITES,
    sensitive=False,
)
def save_draft(request: HttpRequest, instrument_id: uuid.UUID) -> JsonResponse:
    definition = parse_body(request, s.SurveyDefinitionBody).definition
    found = instruments.save_draft(
        current_user(request), instrument_id, definition, expected=if_match(request), now=timezone.now()
    )
    return show.instrument_response(found)


@writes(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "discardSurveyDraft",
        "Discard the draft of a survey's next version.",
        BUILDER_TAG,
        s.SurveyInstrumentResponse,
        request=EmptyRequest,
        errors=(404,),
    ),
    recall=_again,
    versioned=True,
    limit=WRITES,
    sensitive=False,
)
def discard_draft(request: HttpRequest, instrument_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    found = instruments.discard_draft(
        current_user(request), instrument_id, expected=if_match(request), now=timezone.now()
    )
    return show.instrument_response(found)


@reads(
    Action.SURVEY_VIEW,
    EndpointSpec(
        "listSurveyFigures",
        "Numbers of the system that a survey's text can name. A campaign keeps those it opened with.",
        BUILDER_TAG,
        s.SurveyFigureList,
    ),
    sensitive=False,
)
def list_figures(request: HttpRequest) -> JsonResponse:
    found = current_figures(now=timezone.now())
    return respond(
        s.SurveyFigureList(items=[s.SurveyFigure(key=item.key, label=item.label, words=item.words) for item in found])
    )


@endpoint(
    EndpointSpec(
        "checkSurveyDefinition",
        "Check questions and conditions as publishing would. Nothing is saved.",
        BUILDER_TAG,
        s.SurveyDefinitionCheck,
        request=s.SurveyDefinitionBody,
        errors=(422,),
    )
)
@require_authenticated
@require_policy(Action.SURVEY_MANAGE)
@rate_limited(CHECKS.scope, CHECKS.attempts, CHECKS.window_seconds, lambda request: str(current_user(request).pk))
def check_definition(request: HttpRequest) -> JsonResponse:
    definition = parse_body(request, s.SurveyDefinitionBody).definition
    problems = instruments.check_definition(current_user(request), definition, now=timezone.now())
    return respond(
        s.SurveyDefinitionCheck(
            problems=[
                s.SurveyProblem(code=problem.code, question_id=problem.question_id, message=problem.message)
                for problem in problems
            ]
        )
    )


@writes(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "publishSurveyDraft",
        "Publish the draft. From then on this version never changes.",
        BUILDER_TAG,
        s.SurveyInstrumentResponse,
        request=EmptyRequest,
        errors=(404, 422),
    ),
    recall=_again,
    versioned=True,
    limit=CHECKS,
    sensitive=False,
)
def publish(request: HttpRequest, instrument_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    found = instruments.publish(current_user(request), instrument_id, expected=if_match(request), now=timezone.now())
    return show.instrument_response(found)


@writes(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "cloneSurveyTemplate",
        "Start a new survey as a copy of one version of this one.",
        BUILDER_TAG,
        s.SurveyInstrumentResponse,
        status=201,
        request=s.SurveyInstrumentClone,
        errors=(404,),
    ),
    recall=_again,
    limit=WRITES,
    sensitive=False,
)
def clone(request: HttpRequest, instrument_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.SurveyInstrumentClone)
    found = instruments.clone(
        current_user(request), instrument_id, body.version_id, code=body.code, scope=body.scope, now=timezone.now()
    )
    return show.instrument_response(found, 201)


@writes(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "retireSurveyVersion",
        "Retire a published version. Campaigns already open with it carry on.",
        BUILDER_TAG,
        s.SurveyInstrumentResponse,
        request=EmptyRequest,
        errors=(404,),
    ),
    recall=_again,
    versioned=True,
    limit=WRITES,
    sensitive=False,
)
def retire_version(request: HttpRequest, instrument_id: uuid.UUID, version_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    found = instruments.retire_version(
        current_user(request), instrument_id, version_id, expected=if_match(request), now=timezone.now()
    )
    return show.instrument_response(found)

from __future__ import annotations

import uuid

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.utils import timezone

from apps.exports.models import ExportFormat
from apps.exports.services.rendering import FORMATS
from apps.identity.api.decorators import (
    current_user,
    rate_limited,
    require_authenticated,
    require_policy,
    require_step_up_mfa,
)
from apps.identity.api.endpoints import disclose, reads, writes
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery, EmptyRequest
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match
from apps.surveys.api import presenters as show
from apps.surveys.api import schemas as s
from apps.surveys.api.common import CAMPAIGN_TAG, WRITES
from apps.surveys.services import campaigns, results, submissions

_CSV = FORMATS[ExportFormat.CSV]


def _again(request: HttpRequest, campaign_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return show.campaign_response(campaigns.get_campaign(current_user(request), campaign_id, now=timezone.now()))


@reads(
    Action.SURVEY_VIEW,
    EndpointSpec(
        "listSurveyCampaigns",
        "Surveys sent out or being prepared, newest first.",
        CAMPAIGN_TAG,
        s.SurveyCampaignPage,
        query=s.SurveyCampaignQuery,
    ),
    sensitive=False,
)
def list_campaigns(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.SurveyCampaignQuery)
    page = campaigns.list_campaigns(
        current_user(request), status=query.status, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    return respond(s.SurveyCampaignPage(items=[show.campaign(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "createSurveyCampaign",
        "Prepare to send one published version of a survey.",
        CAMPAIGN_TAG,
        s.SurveyCampaignResponse,
        status=201,
        request=s.SurveyCampaignCreate,
    ),
    recall=_again,
    limit=WRITES,
    sensitive=False,
)
def create_campaign(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.SurveyCampaignCreate)
    found = campaigns.create_campaign(
        current_user(request),
        instrument_id=body.instrument_id,
        template_version=body.template_version,
        terms=campaigns.Terms(
            title=body.title,
            mode=body.mode,
            min_k_anonymity=body.min_k_anonymity,
            allows_free_text=body.allows_free_text,
            closes_on=body.closes_on,
        ),
        scope=body.scope,
        now=timezone.now(),
    )
    return show.campaign_response(found, 201)


@reads(
    Action.SURVEY_VIEW,
    EndpointSpec("getSurveyCampaign", "One campaign.", CAMPAIGN_TAG, s.SurveyCampaignResponse, errors=(404,)),
    etag=True,
    sensitive=False,
)
def get_campaign(request: HttpRequest, campaign_id: uuid.UUID) -> JsonResponse:
    return _again(request, campaign_id)


@writes(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "updateSurveyCampaign",
        "Change a campaign that has not opened.",
        CAMPAIGN_TAG,
        s.SurveyCampaignResponse,
        request=s.SurveyCampaignPatch,
        errors=(404,),
    ),
    recall=_again,
    versioned=True,
    limit=WRITES,
    sensitive=False,
)
def update_campaign(request: HttpRequest, campaign_id: uuid.UUID) -> JsonResponse:
    changes = parse_body(request, s.SurveyCampaignPatch).sent()
    found = campaigns.update_campaign(
        current_user(request), campaign_id, changes, expected=if_match(request), now=timezone.now()
    )
    return show.campaign_response(found)


@writes(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "deleteSurveyCampaign",
        "Delete a campaign that has not opened.",
        CAMPAIGN_TAG,
        None,
        status=204,
        errors=(404,),
    ),
    recall=_again,
    versioned=True,
    limit=WRITES,
    sensitive=False,
)
def delete_campaign(request: HttpRequest, campaign_id: uuid.UUID) -> HttpResponse:
    campaigns.delete_campaign(current_user(request), campaign_id, expected=if_match(request), now=timezone.now())
    return HttpResponse(status=204)


@reads(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "countSurveyAudience",
        "How many graduates the campaign would go to if it opened now, without naming any.",
        CAMPAIGN_TAG,
        s.SurveyAudience,
        errors=(404,),
    ),
    sensitive=False,
)
def count_audience(request: HttpRequest, campaign_id: uuid.UUID) -> JsonResponse:
    count = campaigns.count_audience(current_user(request), campaign_id, None, now=timezone.now())
    return respond(s.SurveyAudience(eligible_count=count))


@writes(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "openSurveyCampaign",
        "Send the survey. From then on the campaign's terms never change.",
        CAMPAIGN_TAG,
        s.SurveyCampaignResponse,
        request=s.SurveyCampaignOpen,
        errors=(404,),
    ),
    recall=_again,
    versioned=True,
    limit=WRITES,
    sensitive=False,
)
def open_campaign(request: HttpRequest, campaign_id: uuid.UUID) -> JsonResponse:
    beneficiary_ids = parse_body(request, s.SurveyCampaignOpen).beneficiary_ids
    found = campaigns.open_campaign(
        current_user(request), campaign_id, beneficiary_ids, expected=if_match(request), now=timezone.now()
    )
    return show.campaign_response(found)


@writes(
    Action.SURVEY_MANAGE,
    EndpointSpec(
        "closeSurveyCampaign",
        "Stop taking answers. Drafts not sent by then are deleted.",
        CAMPAIGN_TAG,
        s.SurveyCampaignResponse,
        request=EmptyRequest,
        errors=(404,),
    ),
    recall=_again,
    versioned=True,
    limit=WRITES,
    sensitive=False,
)
def close_campaign(request: HttpRequest, campaign_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    found = campaigns.close_campaign(current_user(request), campaign_id, expected=if_match(request), now=timezone.now())
    return show.campaign_response(found)


@reads(
    Action.SURVEY_VIEW,
    EndpointSpec(
        "getSurveyResults",
        "Figures for a whole campaign, leaving out any that would tell about too few people.",
        CAMPAIGN_TAG,
        s.SurveyResults,
        errors=(404, 409),
    ),
    sensitive=False,
)
def get_results(request: HttpRequest, campaign_id: uuid.UUID) -> JsonResponse:
    return respond(show.results(results.campaign_results(current_user(request), campaign_id, now=timezone.now())))


@endpoint(
    EndpointSpec(
        "downloadSurveyResults",
        "The same figures as a spreadsheet file.",
        CAMPAIGN_TAG,
        None,
        request=EmptyRequest,
        response_media=(_CSV.mime.partition(";")[0],),
        errors=(404, 409),
    )
)
@require_authenticated
@require_policy(Action.EXPORT_REQUEST)
@require_step_up_mfa()
@rate_limited("surveys:results-download", 30, 3600, lambda request: str(current_user(request).pk))
def download_results(request: HttpRequest, campaign_id: uuid.UUID) -> HttpResponse:
    parse_body(request, EmptyRequest)
    content = results.export_results(current_user(request), campaign_id, now=timezone.now())
    response = HttpResponse(content, content_type=_CSV.mime)
    response["Content-Disposition"] = f'attachment; filename="survey-results-{campaign_id}{_CSV.extension}"'
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response


@reads(
    Action.SURVEY_VIEW,
    EndpointSpec(
        "listSurveyAnswerSets",
        "Who has answered, newest first. Always empty for an anonymous campaign.",
        CAMPAIGN_TAG,
        s.SurveyAnswerSetPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_submissions(request: HttpRequest, campaign_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = submissions.list_submissions(
        current_user(request), campaign_id, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    disclose(request, submissions.SUBMISSION, [row.pk for row in page.items])
    return respond(
        s.SurveyAnswerSetPage(items=[show.answer_set_summary(row) for row in page.items], next_cursor=page.next_cursor)
    )

"""A graduate's own surveys.

Saving and sending take no Idempotency-Key. The server remembers such a request by who sent it, when, and a digest
of its body, and a digest of anonymous answers is enough to find them again. A repeat is harmless without one: a
saved draft needs the version it was made from, and a survey is sent once."""

from __future__ import annotations

import uuid
from collections.abc import Callable

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import current_user, rate_limited, require_authenticated, require_policy
from apps.identity.api.endpoints import RateLimit, View, reads
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match, require_if_match, sends_etag
from apps.surveys.api import presenters as show
from apps.surveys.api import schemas as s
from apps.surveys.api.common import PORTAL_TAG
from apps.surveys.services import portal

# A little over what a page left open sends, saving every half minute at most.
_SAVES = RateLimit("surveys:save-draft", attempts=180, window_seconds=3600)
_SENDS = RateLimit("surveys:submit", attempts=30, window_seconds=3600)


def _answers(spec: EndpointSpec, limit: RateLimit) -> Callable[[View], View]:
    def decorate(view: View) -> View:
        checked = rate_limited(
            limit.scope, limit.attempts, limit.window_seconds, lambda request: str(current_user(request).pk)
        )(view)
        checked = require_if_match(sends_etag(checked))
        return endpoint(spec)(require_authenticated(require_policy(Action.PORTAL_SURVEY_SUBMIT)(checked)))

    return decorate


@reads(
    Action.PORTAL_SURVEY_SUBMIT,
    EndpointSpec(
        "listPortalSurveys",
        "Surveys sent to you, newest first.",
        PORTAL_TAG,
        s.PortalSurveyPage,
        query=CursorQuery,
        errors=(404,),
    ),
    sensitive=False,
)
def list_surveys(request: HttpRequest) -> JsonResponse:
    query, now = parse_query(request, CursorQuery), timezone.now()
    page = portal.list_own_surveys(current_user(request), cursor=query.cursor, limit=query.limit, now=now)
    today = timezone.localdate(now)
    return respond(
        s.PortalSurveyPage(items=[show.own_summary(row, today) for row in page.items], next_cursor=page.next_cursor)
    )


@reads(
    Action.PORTAL_SURVEY_SUBMIT,
    EndpointSpec(
        "getPortalSurvey",
        "One of your surveys, with what you have entered so far.",
        PORTAL_TAG,
        s.PortalSurveyResponse,
        errors=(404,),
    ),
    etag=True,
    sensitive=False,
)
def get_survey(request: HttpRequest, assignment_id: uuid.UUID) -> JsonResponse:
    now = timezone.now()
    found = portal.get_own_survey(current_user(request), assignment_id, now=now)
    return show.own_survey_response(found, timezone.localdate(now))


@_answers(
    EndpointSpec(
        "savePortalSurveyDraft",
        "Keep what you have entered so far. Only you can read it.",
        PORTAL_TAG,
        s.PortalSurveyResponse,
        request=s.PortalSurveyAnswers,
        errors=(404, 409),
    ),
    _SAVES,
)
def save_draft(request: HttpRequest, assignment_id: uuid.UUID) -> JsonResponse:
    answers, now = parse_body(request, s.PortalSurveyAnswers).answers, timezone.now()
    found = portal.save_own_draft(current_user(request), assignment_id, answers, expected=if_match(request), now=now)
    return show.own_survey_response(found, timezone.localdate(now))


@_answers(
    EndpointSpec(
        "submitPortalSurvey",
        "Send your answers. They cannot be changed afterwards.",
        PORTAL_TAG,
        s.PortalSurveyResponse,
        request=s.PortalSurveyAnswers,
        errors=(404, 409),
    ),
    _SENDS,
)
def submit(request: HttpRequest, assignment_id: uuid.UUID) -> JsonResponse:
    answers, now = parse_body(request, s.PortalSurveyAnswers).answers, timezone.now()
    found = portal.submit_own_survey(current_user(request), assignment_id, answers, expected=if_match(request), now=now)
    return show.own_survey_response(found, timezone.localdate(now))

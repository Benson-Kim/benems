from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import current_user, idempotent_endpoint, require_authenticated, require_policy
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match, require_if_match, sends_etag, with_etag
from apps.teams.api import presenters
from apps.teams.api.common import TAG, team_reads, team_writes
from apps.teams.api.schemas import duties as s
from apps.teams.services import duties, queries
from apps.teams.services.queries import DutyView


def _receipt(view: DutyView, status: int = 200) -> JsonResponse:
    return with_etag(respond(presenters.duty(view), status), view.duty.version)


def _handover(handed_over: DutyView, next_duty: DutyView) -> JsonResponse:
    """The ETag is that of the duty handed over, which the request names."""
    return with_etag(respond(presenters.handover(handed_over, next_duty)), handed_over.duty.version)


def _read(request: HttpRequest, duty_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return _receipt(queries.get_duty(current_user(request), duty_id, now=timezone.now()))


def _read_handover(request: HttpRequest, next_duty_id: uuid.UUID, /, *, duty_id: uuid.UUID) -> JsonResponse:
    return _handover(*queries.get_handover(current_user(request), duty_id, next_duty_id, now=timezone.now()))


@endpoint(
    EndpointSpec(
        "listDuties",
        "Duties in the caller's scope, and their own, newest first.",
        TAG,
        s.DutyListResponse,
        query=s.DutyQuery,
        errors=(428,),
    )
)
@require_authenticated
@team_reads
def list_duties(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.DutyQuery)
    page = queries.list_duties(
        current_user(request),
        queries.DutyFilters(**query.model_dump(exclude={"cursor", "limit"})),
        cursor=query.cursor,
        limit=query.limit,
        now=timezone.now(),
    )
    return respond(presenters.duties(page))


@endpoint(
    EndpointSpec(
        "createDuty",
        "Give a team member a duty. It gives them no access.",
        TAG,
        s.DutyResponse,
        status=201,
        request=s.DutyCreate,
        errors=(404, 428),
    )
)
@require_authenticated
@team_writes
@require_policy(Action.TEAM_MANAGE)
@sends_etag
@idempotent_endpoint(recall=_read)
def create_duty(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.DutyCreate)
    new = duties.NewDuty(**dict(body))
    return _receipt(duties.create_duty(current_user(request), new, now=timezone.now()), status=201)


@endpoint(EndpointSpec("getDuty", "One duty.", TAG, s.DutyResponse, errors=(404, 428)))
@require_authenticated
@team_reads
@sends_etag
def get_duty(request: HttpRequest, duty_id: uuid.UUID) -> JsonResponse:
    return _receipt(queries.get_duty(current_user(request), duty_id, now=timezone.now()))


@endpoint(
    EndpointSpec(
        "updateDuty",
        "Change where a duty applies or when. Moving it needs authority over both places.",
        TAG,
        s.DutyResponse,
        request=s.DutyPatch,
        errors=(404,),
    )
)
@require_authenticated
@team_writes
@require_policy(Action.TEAM_MANAGE)
@require_if_match
@idempotent_endpoint(recall=_read)
def update_duty(request: HttpRequest, duty_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.DutyPatch)
    return _receipt(
        duties.update_duty(
            current_user(request), duty_id, body.changes(), expected=if_match(request), now=timezone.now()
        )
    )


@endpoint(
    EndpointSpec(
        "handOverDuty",
        "End a duty and give it to someone else from the next day. It cannot be undone.",
        TAG,
        s.DutyHandoverResponse,
        request=s.DutyHandover,
        errors=(404,),
    )
)
@require_authenticated
@team_writes
@require_policy(Action.TEAM_MANAGE)
@require_if_match
@idempotent_endpoint(recall=_read_handover, part="next_duty")
def hand_over_duty(request: HttpRequest, duty_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.DutyHandover)
    handed_over, next_duty = duties.hand_over_duty(
        current_user(request),
        duty_id,
        to_member_id=body.to_member_id,
        until_date=body.until_date,
        expected=if_match(request),
        now=timezone.now(),
    )
    return _handover(handed_over, next_duty)

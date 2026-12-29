from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.finance.api import budget_presenters as show
from apps.finance.api import budget_schemas as s
from apps.finance.api.common import BUDGET_TAG, WRITES
from apps.finance.selectors import committee_budgets as pages
from apps.finance.services import encumbrances
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import reads, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match


def _again(request: HttpRequest, encumbrance_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return _answer(request, encumbrance_id)


def _answer(request: HttpRequest, encumbrance_id: uuid.UUID, status: int = 200) -> JsonResponse:
    view = pages.describe_encumbrance(current_user(request), encumbrance_id, now=timezone.now())
    return show.encumbrance_response(view, status)


@reads(
    Action.FINANCE_BUDGET_VIEW,
    EndpointSpec(
        "listEncumbrances",
        "Money promised under a budget line, newest first. Only the committee's own people and the keepers see it.",
        BUDGET_TAG,
        s.EncumbrancePage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_encumbrances(request: HttpRequest, line_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = pages.list_encumbrances(
        current_user(request), line_id, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    return respond(
        s.EncumbrancePage(items=[show.encumbrance(view) for view in page.items], next_cursor=page.next_cursor)
    )


@writes(
    Action.FINANCE_BUDGET_KEEP,
    EndpointSpec(
        "createEncumbrance",
        "Reserve money of a pool under a budget line, within its ceiling and the conditions on the money.",
        BUDGET_TAG,
        s.EncumbranceResponse,
        status=201,
        request=s.EncumbranceCreate,
        errors=(404, 409, 429),
    ),
    recall=_again,
    step_up=True,
    limit=WRITES,
)
def create_encumbrance(request: HttpRequest, line_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.EncumbranceCreate)
    row = encumbrances.encumber(
        current_user(request),
        line_id,
        encumbrances.Commitment(
            fund_pool_id=body.fund_pool_id,
            source_type=body.source_type,
            source_id=body.source_id or uuid.uuid4(),
            description=body.description,
            amount_minor=body.amount_minor,
        ),
        now=timezone.now(),
    )
    return _answer(request, row.pk, 201)


@writes(
    Action.FINANCE_BUDGET_KEEP,
    EndpointSpec(
        "releaseEncumbrance",
        "Give back reserved money that will not be spent, in part or whole.",
        BUDGET_TAG,
        s.EncumbranceResponse,
        request=s.EncumbranceRelease,
        errors=(404, 409, 429),
    ),
    recall=_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def release_encumbrance(request: HttpRequest, encumbrance_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.EncumbranceRelease)
    encumbrances.release(
        current_user(request),
        encumbrance_id,
        amount_minor=body.amount_minor,
        reason=body.reason,
        expected=if_match(request),
        now=timezone.now(),
    )
    return _answer(request, encumbrance_id)


@reads(
    Action.FINANCE_BUDGET_VIEW,
    EndpointSpec(
        "listEncumbranceEvents",
        "What happened to an encumbrance, oldest first.",
        BUDGET_TAG,
        s.EncumbranceEventPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_events(request: HttpRequest, encumbrance_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = pages.list_encumbrance_events(
        current_user(request), encumbrance_id, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    return respond(
        s.EncumbranceEventPage(
            items=[show.encumbrance_event(view) for view in page.items], next_cursor=page.next_cursor
        )
    )

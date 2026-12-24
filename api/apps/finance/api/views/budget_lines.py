from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse

from apps.finance.api import schemas as s
from apps.finance.api.presenters import line_response
from apps.finance.selectors import budgets as selectors
from apps.finance.services import budgets
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import in_actor_transaction, reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match


@in_actor_transaction
def _read_line(request: HttpRequest, line_id: uuid.UUID, /, **_: object) -> JsonResponse:
    line = selectors.get_line(current_user(request), line_id)
    return versioned_response(line_response(line), line.version)


@reads(
    Action.BUDGET_VIEW,
    EndpointSpec(
        "listBudgetLines",
        "The budget lines of an event, oldest first.",
        "finance",
        s.BudgetLineListResponse,
        query=CursorQuery,
        errors=(404,),
    ),
    sensitive=False,
)
@in_actor_transaction
def list_lines(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = selectors.list_lines(current_user(request), event_id, cursor=query.cursor, limit=query.limit)
    return respond(
        s.BudgetLineListResponse(items=[line_response(item) for item in page.items], next_cursor=page.next_cursor)
    )


@writes(
    Action.BUDGET_EDIT,
    EndpointSpec(
        "createBudgetLine",
        "Plan spending on an event. The line has no money until a fund pool is attached to it.",
        "finance",
        s.BudgetLineResponse,
        status=201,
        request=s.BudgetLineCreate,
        errors=(404,),
    ),
    recall=_read_line,
    sensitive=False,
)
def create_line(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.BudgetLineCreate)
    draft = budgets.LineDraft(
        currency=body.currency,
        category=body.category,
        description=body.description,
        planned_minor=body.planned_minor,
    )
    line = budgets.create_line(current_user(request), event_id, draft)
    return versioned_response(line_response(line), line.version, status=201)


@reads(
    Action.BUDGET_VIEW,
    EndpointSpec("getBudgetLine", "One budget line.", "finance", s.BudgetLineResponse, errors=(404,)),
    etag=True,
    sensitive=False,
)
def get_line(request: HttpRequest, line_id: uuid.UUID) -> JsonResponse:
    return _read_line(request, line_id)


@writes(
    Action.BUDGET_EDIT,
    EndpointSpec(
        "updateBudgetLine",
        "Change a budget line. Raising the plan of a funded line needs authority over fund pools.",
        "finance",
        s.BudgetLineResponse,
        request=s.BudgetLineUpdate,
        errors=(404,),
    ),
    recall=_read_line,
    versioned=True,
    sensitive=False,
)
def update_line(request: HttpRequest, line_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.BudgetLineUpdate)
    line = budgets.update_line(current_user(request), line_id, body.sent(), if_match(request))
    return versioned_response(line_response(line), line.version)


@writes(
    Action.FUND_POOL_MANAGE,
    EndpointSpec(
        "fundBudgetLine",
        "Choose the fund pool that pays for a line. Fixed while any of its money is reserved or spent.",
        "finance",
        s.BudgetLineResponse,
        request=s.BudgetLineFunding,
        errors=(404,),
    ),
    recall=_read_line,
    versioned=True,
    step_up=True,
    sensitive=False,
)
def fund_line(request: HttpRequest, line_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.BudgetLineFunding)
    line = budgets.fund_line(current_user(request), line_id, body.fund_pool_id, if_match(request))
    return versioned_response(line_response(line), line.version)

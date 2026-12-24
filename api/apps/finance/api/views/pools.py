from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse

from apps.finance.api import schemas as s
from apps.finance.api.presenters import movement_response, pool_response
from apps.finance.models import FundPool
from apps.finance.selectors import pools as selectors
from apps.finance.services import pools
from apps.identity.api.decorators import current_user
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery
from apps.identity.domain.policy import Action
from apps.platform.api.compose import reads, respond_versioned, writes
from apps.platform.http.etag import if_match


def _changed_pool(pool: FundPool, status: int = 200) -> JsonResponse:
    return respond_versioned(pool_response(pool), pool.version, status=status)


@reads(
    EndpointSpec("listFundPools", "Fund pools, newest first.", "finance", s.FundPoolListResponse, query=CursorQuery),
    Action.BUDGET_VIEW,
)
def list_pools(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = selectors.list_pools(current_user(request), cursor=query.cursor, limit=query.limit)
    return respond(
        s.FundPoolListResponse(items=[pool_response(item) for item in page.items], next_cursor=page.next_cursor)
    )


@writes(
    EndpointSpec(
        "createFundPool",
        "Open an empty fund pool in one currency.",
        "finance",
        s.FundPoolResponse,
        status=201,
        request=s.FundPoolCreate,
    ),
    Action.FUND_POOL_MANAGE,
    find=selectors.get_pool,
    step_up=True,
)
def create_pool(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.FundPoolCreate)
    return _changed_pool(pools.create_pool(current_user(request), name=body.name, currency=body.currency), status=201)


@reads(
    EndpointSpec("getFundPool", "One fund pool.", "finance", s.FundPoolDetailResponse, errors=(404,)),
    Action.BUDGET_VIEW,
    etag=True,
)
def get_pool(request: HttpRequest, pool_id: uuid.UUID) -> JsonResponse:
    pool, matches = selectors.get_pool_with_ledger(current_user(request), pool_id)
    detail = s.FundPoolDetailResponse(**pool_response(pool).model_dump(), matches_ledger=matches)
    return respond_versioned(detail, pool.version)


@writes(
    EndpointSpec(
        "updateFundPool",
        "Rename a fund pool.",
        "finance",
        s.FundPoolResponse,
        request=s.FundPoolUpdate,
        errors=(404,),
    ),
    Action.FUND_POOL_MANAGE,
    find=selectors.get_pool,
    if_match=True,
)
def update_pool(request: HttpRequest, pool_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.FundPoolUpdate)
    return _changed_pool(pools.rename_pool(current_user(request), pool_id, body.name, if_match(request)))


@writes(
    EndpointSpec(
        "adjustFundPool",
        "Deposit money into a pool, or withdraw money that is not reserved or spent.",
        "finance",
        s.FundPoolResponse,
        status=201,
        request=s.FundPoolAdjustment,
        errors=(404,),
    ),
    Action.FUND_POOL_MANAGE,
    find=selectors.get_pool,
    if_match=True,
    step_up=True,
)
def adjust_pool(request: HttpRequest, pool_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.FundPoolAdjustment)
    pool = pools.adjust_pool(
        current_user(request),
        pool_id,
        kind=body.kind,
        amount_minor=body.amount_minor,
        reason=body.reason,
        if_match=if_match(request),
    )
    return _changed_pool(pool, status=201)


@reads(
    EndpointSpec(
        "listFundMovements",
        "Every change to a pool's balances, newest first.",
        "finance",
        s.FundMovementListResponse,
        query=CursorQuery,
        errors=(404,),
    ),
    Action.BUDGET_VIEW,
)
def list_movements(request: HttpRequest, pool_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = selectors.list_movements(current_user(request), pool_id, cursor=query.cursor, limit=query.limit)
    return respond(
        s.FundMovementListResponse(items=[movement_response(item) for item in page.items], next_cursor=page.next_cursor)
    )

from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse

from apps.finance.api import schemas as s
from apps.finance.api.presenters import movement_response, pool_response
from apps.finance.models import FundPool
from apps.finance.selectors import pools as selectors
from apps.finance.services import pools
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import in_actor_transaction, reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match


def _pool(pool: FundPool, status: int = 200) -> JsonResponse:
    return versioned_response(pool_response(pool), pool.version, status)


@in_actor_transaction
def _read_pool(request: HttpRequest, pool_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return _pool(selectors.get_pool(current_user(request), pool_id))


@reads(
    Action.BUDGET_VIEW,
    EndpointSpec("listFundPools", "Fund pools, newest first.", "finance", s.FundPoolListResponse, query=CursorQuery),
    sensitive=False,
)
@in_actor_transaction
def list_pools(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = selectors.list_pools(current_user(request), cursor=query.cursor, limit=query.limit)
    return respond(
        s.FundPoolListResponse(items=[pool_response(item) for item in page.items], next_cursor=page.next_cursor)
    )


@writes(
    Action.FUND_POOL_MANAGE,
    EndpointSpec(
        "createFundPool",
        "Open an empty fund pool in one currency.",
        "finance",
        s.FundPoolResponse,
        status=201,
        request=s.FundPoolCreate,
    ),
    recall=_read_pool,
    step_up=True,
    sensitive=False,
)
def create_pool(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.FundPoolCreate)
    return _pool(pools.create_pool(current_user(request), name=body.name, currency=body.currency), status=201)


@reads(
    Action.BUDGET_VIEW,
    EndpointSpec("getFundPool", "One fund pool.", "finance", s.FundPoolDetailResponse, errors=(404,)),
    etag=True,
    sensitive=False,
)
@in_actor_transaction
def get_pool(request: HttpRequest, pool_id: uuid.UUID) -> JsonResponse:
    pool, matches = selectors.get_pool_with_ledger(current_user(request), pool_id)
    detail = s.FundPoolDetailResponse(**pool_response(pool).model_dump(), matches_ledger=matches)
    return versioned_response(detail, pool.version)


@writes(
    Action.FUND_POOL_MANAGE,
    EndpointSpec(
        "updateFundPool",
        "Rename a fund pool.",
        "finance",
        s.FundPoolResponse,
        request=s.FundPoolUpdate,
        errors=(404,),
    ),
    recall=_read_pool,
    versioned=True,
    sensitive=False,
)
def update_pool(request: HttpRequest, pool_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.FundPoolUpdate)
    return _pool(pools.rename_pool(current_user(request), pool_id, body.name, if_match(request)))


@writes(
    Action.FUND_POOL_MANAGE,
    EndpointSpec(
        "adjustFundPool",
        "Deposit money into a pool, or withdraw money that is not reserved or spent.",
        "finance",
        s.FundPoolResponse,
        status=201,
        request=s.FundPoolAdjustment,
        errors=(404,),
    ),
    recall=_read_pool,
    versioned=True,
    step_up=True,
    sensitive=False,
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
    return _pool(pool, status=201)


@reads(
    Action.BUDGET_VIEW,
    EndpointSpec(
        "listFundMovements",
        "Every change to a pool's balances, newest first.",
        "finance",
        s.FundMovementListResponse,
        query=CursorQuery,
        errors=(404,),
    ),
    sensitive=False,
)
@in_actor_transaction
def list_movements(request: HttpRequest, pool_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = selectors.list_movements(current_user(request), pool_id, cursor=query.cursor, limit=query.limit)
    return respond(
        s.FundMovementListResponse(items=[movement_response(item) for item in page.items], next_cursor=page.next_cursor)
    )

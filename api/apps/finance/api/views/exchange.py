from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.finance.api import fx_presenters as show
from apps.finance.api import fx_schemas as s
from apps.finance.api.common import TAG, WRITES
from apps.finance.selectors import exchange
from apps.finance.services import fx_quotes, fx_transfers
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import reads, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery, EmptyRequest
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match


def _quote_again(request: HttpRequest, quote_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return show.quote_response(exchange.get_quote(current_user(request), quote_id, now=timezone.now()))


def _transfer_again(request: HttpRequest, transfer_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return show.transfer_response(exchange.get_transfer(current_user(request), transfer_id, now=timezone.now()))


@reads(
    Action.FINANCE_POOL_VIEW,
    EndpointSpec(
        "listExchangeRates",
        "Exchange rates, the latest day first.",
        TAG,
        s.FxQuotePage,
        query=s.FxQuoteQuery,
    ),
)
def list_quotes(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.FxQuoteQuery)
    page = exchange.list_quotes(
        current_user(request),
        base=query.base_currency,
        quote=query.quote_currency,
        in_use=query.in_use,
        cursor=query.cursor,
        limit=query.limit,
        now=timezone.now(),
    )
    return respond(s.FxQuotePage(items=[show.quote(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.FINANCE_POOL_MANAGE,
    EndpointSpec(
        "recordExchangeRate",
        "Record a published exchange rate. A first rate, one more than 5% from the last, and one that replaces a rate "
        "already in use wait for a second person.",
        TAG,
        s.FxQuoteResponse,
        status=201,
        request=s.FxQuoteCreate,
        errors=(409, 429),
    ),
    recall=_quote_again,
    step_up=True,
    limit=WRITES,
)
def record_quote(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.FxQuoteCreate)
    user, now = current_user(request), timezone.now()
    row = fx_quotes.record_quote(
        user,
        fx_quotes.QuoteDetails(
            base=body.base_currency,
            quote=body.quote_currency,
            rate_scaled=body.rate_scaled,
            effective_date=body.effective_date,
            source=body.quote_source,
        ),
        now=now,
    )
    return show.quote_response(exchange.describe_quote(user, row, now=now), 201)


@writes(
    Action.FINANCE_POOL_MANAGE,
    EndpointSpec(
        "approveExchangeRate",
        "Approve an exchange rate somebody else recorded, which puts it in use.",
        TAG,
        s.FxQuoteResponse,
        request=EmptyRequest,
        errors=(404, 409, 429),
    ),
    recall=_quote_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def approve_quote(request: HttpRequest, quote_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    user, now = current_user(request), timezone.now()
    row = fx_quotes.approve_quote(user, quote_id, expected=if_match(request), now=now)
    return show.quote_response(exchange.describe_quote(user, row, now=now))


@writes(
    Action.FINANCE_POOL_MANAGE,
    EndpointSpec(
        "rejectExchangeRate",
        "Turn down an exchange rate that waits for a second person, for good.",
        TAG,
        s.FxQuoteResponse,
        request=s.FxQuoteReject,
        errors=(404, 409, 429),
    ),
    recall=_quote_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def reject_quote(request: HttpRequest, quote_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, s.FxQuoteReject).reason
    user, now = current_user(request), timezone.now()
    row = fx_quotes.reject_quote(user, quote_id, reason, expected=if_match(request), now=now)
    return show.quote_response(exchange.describe_quote(user, row, now=now))


@reads(
    Action.FINANCE_POOL_VIEW,
    EndpointSpec(
        "listExchangeTransfers",
        "Transfers between fund pools in two currencies, newest first.",
        TAG,
        s.FxTransferPage,
        query=CursorQuery,
    ),
)
def list_transfers(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = exchange.list_transfers(current_user(request), cursor=query.cursor, limit=query.limit, now=timezone.now())
    return respond(s.FxTransferPage(items=[show.transfer(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.FINANCE_POOL_MANAGE,
    EndpointSpec(
        "initiateExchangeTransfer",
        "Fix the figures of a transfer between two currencies. No money moves until it is approved and settled.",
        TAG,
        s.FxTransferResponse,
        status=201,
        request=s.FxTransferCreate,
        errors=(404, 409, 429),
    ),
    recall=_transfer_again,
    step_up=True,
    limit=WRITES,
)
def initiate_transfer(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.FxTransferCreate)
    user, now = current_user(request), timezone.now()
    row = fx_transfers.initiate_fx_transfer(user, fx_transfers.TransferDetails(**body.model_dump()), now=now)
    return show.transfer_response(exchange.describe_transfer(user, row, now=now), 201)


@writes(
    Action.FINANCE_POOL_WITHDRAW_APPROVE,
    EndpointSpec(
        "approveExchangeTransfer",
        "Approve the figures of a transfer somebody else started.",
        TAG,
        s.FxTransferResponse,
        request=EmptyRequest,
        errors=(404, 409, 429),
    ),
    recall=_transfer_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def approve_transfer(request: HttpRequest, transfer_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    user, now = current_user(request), timezone.now()
    row = fx_transfers.approve_fx_transfer(user, transfer_id, expected=if_match(request), now=now)
    return show.transfer_response(exchange.describe_transfer(user, row, now=now))


@writes(
    Action.FINANCE_POOL_MANAGE,
    EndpointSpec(
        "settleExchangeTransfer",
        "Record that the money arrived, for good. Whoever started the transfer cannot.",
        TAG,
        s.FxTransferResponse,
        request=EmptyRequest,
        errors=(404, 409, 429),
    ),
    recall=_transfer_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def settle_transfer(request: HttpRequest, transfer_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    user, now = current_user(request), timezone.now()
    row = fx_transfers.settle_fx_transfer(user, transfer_id, expected=if_match(request), now=now)
    return show.transfer_response(exchange.describe_transfer(user, row, now=now))


@writes(
    Action.FINANCE_POOL_MANAGE,
    EndpointSpec(
        "cancelExchangeTransfer",
        "Cancel a transfer that has not been settled, for good.",
        TAG,
        s.FxTransferResponse,
        request=s.FxTransferCancel,
        errors=(404, 409, 429),
    ),
    recall=_transfer_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def cancel_transfer(request: HttpRequest, transfer_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, s.FxTransferCancel).reason
    user, now = current_user(request), timezone.now()
    row = fx_transfers.cancel_fx_transfer(user, transfer_id, reason, expected=if_match(request), now=now)
    return show.transfer_response(exchange.describe_transfer(user, row, now=now))


@reads(
    Action.FINANCE_POOL_VIEW,
    EndpointSpec(
        "listFundPoolLots",
        "What the money in a fund pool cost, by when it came in. The oldest is spent first.",
        TAG,
        s.FxLotPage,
        query=s.FxLotQuery,
        errors=(404,),
    ),
)
def list_lots(request: HttpRequest, pool_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, s.FxLotQuery)
    page = exchange.list_lots(
        current_user(request),
        pool_id,
        spent=query.spent,
        cursor=query.cursor,
        limit=query.limit,
        now=timezone.now(),
    )
    return respond(s.FxLotPage(items=[show.lot(row) for row in page.items], next_cursor=page.next_cursor))

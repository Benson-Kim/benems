from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.finance.api import ledger_presenters as show
from apps.finance.api import ledger_schemas as s
from apps.finance.api.common import TAG, WRITES
from apps.finance.selectors import ledger as read
from apps.finance.services import fiscal_periods
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery, EmptyRequest
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match


def _year_again(
    request: HttpRequest, year_id: uuid.UUID, /, status: int = 200, *, is_answer: bool = False, **_: object
) -> JsonResponse:
    view = read.get_year(current_user(request), year_id, now=timezone.now(), is_answer=is_answer)
    return versioned_response(show.year(view), view.row.version, status)


def _period_again(
    request: HttpRequest, period_id: uuid.UUID, /, *, is_answer: bool = False, **_: object
) -> JsonResponse:
    view = read.get_period(current_user(request), period_id, now=timezone.now(), is_answer=is_answer)
    return versioned_response(show.period(view), view.row.version)


def _reopening_again(
    request: HttpRequest, request_id: uuid.UUID, /, status: int = 200, *, is_answer: bool = False, **_: object
) -> JsonResponse:
    view = read.get_reopen_request(current_user(request), request_id, now=timezone.now(), is_answer=is_answer)
    return versioned_response(show.reopening(view), view.row.version, status)


@reads(
    Action.FINANCE_LEDGER_VIEW,
    EndpointSpec(
        "listFiscalYears",
        "Fiscal years with their periods, latest first.",
        TAG,
        s.FiscalYearPage,
        query=CursorQuery,
    ),
)
def list_years(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = read.list_years(current_user(request), cursor=query.cursor, limit=query.limit, now=timezone.now())
    return respond(s.FiscalYearPage(items=[show.year(view) for view in page.items], next_cursor=page.next_cursor))


@writes(
    Action.FINANCE_LEDGER_KEEP,
    EndpointSpec(
        "createFiscalYear",
        "Open a fiscal year: twelve months and a thirteenth period for adjustments.",
        TAG,
        s.FiscalYearResponse,
        status=201,
        request=s.FiscalYearCreate,
        errors=(409, 429),
    ),
    recall=_year_again,
    step_up=True,
    limit=WRITES,
)
def create_year(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.FiscalYearCreate)
    row = fiscal_periods.create_year(
        current_user(request), name=body.name, starts_on=body.starts_on, now=timezone.now()
    )
    return _year_again(request, row.pk, 201, is_answer=True)


@writes(
    Action.FINANCE_LEDGER_KEEP,
    EndpointSpec(
        "softCloseFiscalPeriod",
        "Stop daily entries in a period. Vouchers that finish it are still taken.",
        TAG,
        s.FiscalPeriodResponse,
        request=EmptyRequest,
        errors=(404, 409, 429),
    ),
    recall=_period_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def soft_close(request: HttpRequest, period_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    fiscal_periods.soft_close(current_user(request), period_id, expected=if_match(request), now=timezone.now())
    return _period_again(request, period_id, is_answer=True)


@writes(
    Action.FINANCE_LEDGER_KEEP,
    EndpointSpec(
        "requestFiscalPeriodClose",
        "Ask for a period to be closed for good. Another person approves it.",
        TAG,
        s.FiscalPeriodResponse,
        request=EmptyRequest,
        errors=(404, 409, 429),
    ),
    recall=_period_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def request_hard_close(request: HttpRequest, period_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    fiscal_periods.request_hard_close(current_user(request), period_id, expected=if_match(request), now=timezone.now())
    return _period_again(request, period_id, is_answer=True)


@writes(
    Action.FINANCE_LEDGER_APPROVE,
    EndpointSpec(
        "approveFiscalPeriodClose",
        "Close a period for good, after somebody else asked for it.",
        TAG,
        s.FiscalPeriodResponse,
        request=EmptyRequest,
        errors=(404, 409, 429),
    ),
    recall=_period_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def approve_hard_close(request: HttpRequest, period_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    fiscal_periods.approve_hard_close(current_user(request), period_id, expected=if_match(request), now=timezone.now())
    return _period_again(request, period_id, is_answer=True)


@writes(
    Action.FINANCE_LEDGER_KEEP,
    EndpointSpec(
        "requestFiscalPeriodReopening",
        "Ask for a closed period to be opened again for some hours. Another person approves it.",
        TAG,
        s.PeriodReopenResponse,
        status=201,
        request=s.PeriodReopenCreate,
        errors=(404, 409, 429),
    ),
    recall=_reopening_again,
    step_up=True,
    limit=WRITES,
)
def request_reopen(request: HttpRequest, period_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.PeriodReopenCreate)
    row = fiscal_periods.request_reopen(
        current_user(request), period_id, reason=body.reason, hours=body.hours, now=timezone.now()
    )
    return _reopening_again(request, row.pk, 201, is_answer=True)


@writes(
    Action.FINANCE_LEDGER_APPROVE,
    EndpointSpec(
        "approveFiscalPeriodReopening",
        "Open a closed period again, from now and for the hours somebody else asked for.",
        TAG,
        s.PeriodReopenResponse,
        request=EmptyRequest,
        errors=(404, 409, 429),
    ),
    recall=_reopening_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def approve_reopen(request: HttpRequest, request_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    fiscal_periods.approve_reopen(current_user(request), request_id, expected=if_match(request), now=timezone.now())
    return _reopening_again(request, request_id, is_answer=True)

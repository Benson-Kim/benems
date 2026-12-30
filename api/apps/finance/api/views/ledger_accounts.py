from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.finance.api import ledger_presenters as show
from apps.finance.api import ledger_schemas as s
from apps.finance.api.common import TAG, WRITES
from apps.finance.domain.rules import local_day
from apps.finance.selectors import ledger as read
from apps.finance.services import chart
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match


def _respond(request: HttpRequest, account_id: uuid.UUID, *, is_answer: bool = True, status: int = 200) -> JsonResponse:
    view = read.get_account(current_user(request), account_id, now=timezone.now(), is_answer=is_answer)
    return versioned_response(show.account(view), view.row.version, status)


def _again(request: HttpRequest, account_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return _respond(request, account_id, is_answer=False)


@reads(
    Action.FINANCE_LEDGER_VIEW,
    EndpointSpec("listLedgerAccounts", "The chart of accounts, by code.", TAG, s.AccountPage, query=CursorQuery),
)
def list_accounts(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = read.list_accounts(current_user(request), cursor=query.cursor, limit=query.limit, now=timezone.now())
    return respond(s.AccountPage(items=[show.account(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.FINANCE_LEDGER_KEEP,
    EndpointSpec(
        "createLedgerAccount",
        "Add an account. Only its name and whether it takes entries can change later.",
        TAG,
        s.AccountResponse,
        status=201,
        request=s.AccountCreate,
        errors=(404, 409, 429),
    ),
    recall=_again,
    step_up=True,
    limit=WRITES,
)
def create_account(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.AccountCreate)
    row = chart.create_account(
        current_user(request),
        chart.AccountDetails(
            code=body.code,
            name=body.name,
            account_type=body.account_type,
            normal_balance=body.normal_balance,
            parent_id=body.parent_id,
            net_asset_class=body.net_asset_class,
            functional_expense_class=body.functional_expense_class,
            currency_lock=body.currency_lock,
            is_posting_allowed=body.is_posting_allowed,
        ),
        now=timezone.now(),
    )
    return _respond(request, row.pk, status=201)


@writes(
    Action.FINANCE_LEDGER_KEEP,
    EndpointSpec(
        "updateLedgerAccount",
        "Rename an account, or open or close it to new entries.",
        TAG,
        s.AccountResponse,
        request=s.AccountPatch,
        errors=(404, 409, 429),
    ),
    recall=_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def update_account(request: HttpRequest, account_id: uuid.UUID) -> JsonResponse:
    changes = parse_body(request, s.AccountPatch).sent()
    row = chart.update_account(
        current_user(request), account_id, changes, expected=if_match(request), now=timezone.now()
    )
    return _respond(request, row.pk)


@reads(
    Action.FINANCE_LEDGER_VIEW,
    EndpointSpec(
        "getTrialBalance",
        "What was posted to each account up to and on a day, in its own and in the functional currency.",
        TAG,
        s.TrialBalanceResponse,
        query=s.TrialBalanceQuery,
    ),
    sensitive=False,
)
def trial_balance(request: HttpRequest) -> JsonResponse:
    now = timezone.now()
    as_of = parse_query(request, s.TrialBalanceQuery).as_of or local_day(now)
    return respond(show.trial_balance(read.trial_balance(current_user(request), as_of=as_of, now=now)))

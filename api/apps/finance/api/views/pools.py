from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.finance.api import presenters as show
from apps.finance.api import schemas as s
from apps.finance.api.common import TAG, WRITES, refund_answer, withdrawal_answer
from apps.finance.selectors import pages
from apps.finance.services import pools, refunds, withdrawals
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import ArchiveRequest, reads, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery, EmptyRequest
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match


def _pool_again(request: HttpRequest, pool_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return show.pool_response(pages.get_pool(current_user(request), pool_id, now=timezone.now()))


def _withdrawal_again(request: HttpRequest, withdrawal_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return show.withdrawal_response(pages.get_withdrawal(current_user(request), withdrawal_id, now=timezone.now()))


def _refund_again(request: HttpRequest, refund_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return show.refund_response(pages.get_refund(current_user(request), refund_id, now=timezone.now()))


@reads(
    Action.FINANCE_POOL_VIEW,
    EndpointSpec(
        "listFundPools",
        "Fund pools and what each holds, by code.",
        TAG,
        s.FundPoolPage,
        query=s.ArchivableQuery,
    ),
)
def list_pools(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.ArchivableQuery)
    page = pages.list_pools(
        current_user(request), archived=query.archived, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    return respond(s.FundPoolPage(items=[show.pool(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.FINANCE_POOL_MANAGE,
    EndpointSpec(
        "createFundPool",
        "Open an empty fund pool in one currency, which never changes.",
        TAG,
        s.FundPoolResponse,
        status=201,
        request=s.FundPoolCreate,
        errors=(409, 429),
    ),
    recall=_pool_again,
    step_up=True,
    limit=WRITES,
)
def create_pool(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.FundPoolCreate)
    row = pools.create_pool(
        current_user(request), code=body.code, name=body.name, currency=body.currency, now=timezone.now()
    )
    return show.pool_response(row, 201)


@writes(
    Action.FINANCE_POOL_MANAGE,
    EndpointSpec(
        "updateFundPool",
        "Change a fund pool's code or name.",
        TAG,
        s.FundPoolResponse,
        request=s.FundPoolPatch,
        errors=(404, 409, 429),
    ),
    recall=_pool_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def update_pool(request: HttpRequest, pool_id: uuid.UUID) -> JsonResponse:
    changes = parse_body(request, s.FundPoolPatch).sent()
    row = pools.update_pool(current_user(request), pool_id, changes, expected=if_match(request), now=timezone.now())
    return show.pool_response(row)


@writes(
    Action.FINANCE_POOL_MANAGE,
    EndpointSpec(
        "archiveFundPool",
        "Archive an empty fund pool that has no open withdrawal.",
        TAG,
        s.FundPoolResponse,
        request=ArchiveRequest,
        errors=(404, 409, 429),
    ),
    recall=_pool_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def archive_pool(request: HttpRequest, pool_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, ArchiveRequest).reason
    row = pools.archive_pool(current_user(request), pool_id, reason, expected=if_match(request), now=timezone.now())
    return show.pool_response(row)


@writes(
    Action.FINANCE_POOL_MANAGE,
    EndpointSpec(
        "restoreFundPool",
        "Restore an archived fund pool.",
        TAG,
        s.FundPoolResponse,
        request=EmptyRequest,
        errors=(404, 409, 429),
    ),
    recall=_pool_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def restore_pool(request: HttpRequest, pool_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    row = pools.restore_pool(current_user(request), pool_id, expected=if_match(request), now=timezone.now())
    return show.pool_response(row)


@writes(
    Action.FINANCE_POOL_MANAGE,
    EndpointSpec(
        "depositToFundPool",
        "Record money that came into a fund pool, and return the pool with its new balance.",
        TAG,
        s.FundPoolResponse,
        status=201,
        request=s.FundPoolDeposit,
        errors=(404, 409, 429),
    ),
    recall=_pool_again,
    step_up=True,
    limit=WRITES,
)
def deposit(request: HttpRequest, pool_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.FundPoolDeposit)
    row = pools.deposit(
        current_user(request), pool_id, amount_minor=body.amount_minor, reference=body.reference, now=timezone.now()
    )
    return show.pool_response(row, 201)


@reads(
    Action.FINANCE_POOL_VIEW,
    EndpointSpec(
        "listFundPoolMovements",
        "Every movement in or out of a fund pool, newest first.",
        TAG,
        s.PoolMovementPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_pool_movements(request: HttpRequest, pool_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = pages.list_pool_movements(
        current_user(request), pool_id, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    return respond(
        s.PoolMovementPage(items=[show.pool_movement(row) for row in page.items], next_cursor=page.next_cursor)
    )


@reads(
    Action.FINANCE_POOL_VIEW,
    EndpointSpec(
        "listFundPoolRefunds",
        "Money that came back from payments of a fund pool, confirmed or not, newest first.",
        TAG,
        s.RefundPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_refunds(request: HttpRequest, pool_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = pages.list_refunds(
        current_user(request), pool_id, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    return respond(s.RefundPage(items=[show.refund(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.FINANCE_POOL_MANAGE,
    EndpointSpec(
        "recordFundPoolRefund",
        "Record money that came back from a payment, whole or in part. Nothing moves until somebody else confirms it.",
        TAG,
        s.RefundResponse,
        status=201,
        request=s.RefundCreate,
        errors=(404, 409, 429),
    ),
    recall=_refund_again,
    step_up=True,
    limit=WRITES,
)
def record_refund(request: HttpRequest, pool_id: uuid.UUID, movement_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.RefundCreate)
    row = refunds.record_refund(
        current_user(request),
        pool_id,
        movement_id,
        amount_minor=body.amount_minor,
        reference=body.reference,
        now=timezone.now(),
    )
    return refund_answer(request, row, 201)


@writes(
    Action.FINANCE_POOL_WITHDRAW_APPROVE,
    EndpointSpec(
        "confirmFundPoolRefund",
        "Confirm that a refund somebody else recorded is in the bank account, for good. The money returns to the pool.",
        TAG,
        s.RefundResponse,
        request=EmptyRequest,
        errors=(404, 409, 429),
    ),
    recall=_refund_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def confirm_refund(request: HttpRequest, refund_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    row = refunds.confirm_refund(current_user(request), refund_id, expected=if_match(request), now=timezone.now())
    return refund_answer(request, row)


@writes(
    Action.FINANCE_POOL_MANAGE,
    EndpointSpec(
        "rejectFundPoolRefund",
        "Turn down a refund that waits to be confirmed, for good. No money has moved.",
        TAG,
        s.RefundResponse,
        request=s.RefundReject,
        errors=(404, 409, 429),
    ),
    recall=_refund_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def reject_refund(request: HttpRequest, refund_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, s.RefundReject).reason
    row = refunds.reject_refund(
        current_user(request), refund_id, reason, expected=if_match(request), now=timezone.now()
    )
    return refund_answer(request, row)


@reads(
    Action.FINANCE_POOL_VIEW,
    EndpointSpec(
        "listFundPoolWithdrawals",
        "Withdrawals asked of a fund pool, newest first.",
        TAG,
        s.WithdrawalPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_withdrawals(request: HttpRequest, pool_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = pages.list_withdrawals(
        current_user(request), pool_id, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    return respond(s.WithdrawalPage(items=[show.withdrawal(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.FINANCE_POOL_WITHDRAW_REQUEST,
    EndpointSpec(
        "requestFundPoolWithdrawal",
        "Ask for money out of a fund pool. Two other people approve and pay it.",
        TAG,
        s.WithdrawalResponse,
        status=201,
        request=s.WithdrawalCreate,
        errors=(404, 409, 429),
    ),
    recall=_withdrawal_again,
    step_up=True,
    limit=WRITES,
)
def request_withdrawal(request: HttpRequest, pool_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.WithdrawalCreate)
    row = withdrawals.request_withdrawal(
        current_user(request),
        pool_id,
        amount_minor=body.amount_minor,
        purpose=body.purpose,
        reference=body.reference,
        now=timezone.now(),
    )
    return withdrawal_answer(request, row, 201)


@writes(
    Action.FINANCE_POOL_WITHDRAW_APPROVE,
    EndpointSpec(
        "approveFundPoolWithdrawal",
        "Approve a withdrawal somebody else asked for.",
        TAG,
        s.WithdrawalResponse,
        request=s.WithdrawalApprove,
        errors=(404, 409, 429),
    ),
    recall=_withdrawal_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def approve_withdrawal(request: HttpRequest, withdrawal_id: uuid.UUID) -> JsonResponse:
    note = parse_body(request, s.WithdrawalApprove).note
    row = withdrawals.approve_withdrawal(
        current_user(request), withdrawal_id, note=note, expected=if_match(request), now=timezone.now()
    )
    return withdrawal_answer(request, row)


@writes(
    Action.FINANCE_POOL_WITHDRAW_APPROVE,
    EndpointSpec(
        "rejectFundPoolWithdrawal",
        "Reject a withdrawal that has not been paid, for good.",
        TAG,
        s.WithdrawalResponse,
        request=s.WithdrawalReject,
        errors=(404, 409, 429),
    ),
    recall=_withdrawal_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def reject_withdrawal(request: HttpRequest, withdrawal_id: uuid.UUID) -> JsonResponse:
    note = parse_body(request, s.WithdrawalReject).note
    row = withdrawals.reject_withdrawal(
        current_user(request), withdrawal_id, note=note, expected=if_match(request), now=timezone.now()
    )
    return withdrawal_answer(request, row)


@writes(
    Action.FINANCE_POOL_MANAGE,
    EndpointSpec(
        "executeFundPoolWithdrawal",
        "Pay an approved withdrawal, for good. Whoever asked for it or approved it cannot.",
        TAG,
        s.WithdrawalResponse,
        request=EmptyRequest,
        errors=(404, 409, 429),
    ),
    recall=_withdrawal_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def execute_withdrawal(request: HttpRequest, withdrawal_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    row = withdrawals.execute_withdrawal(
        current_user(request), withdrawal_id, expected=if_match(request), now=timezone.now()
    )
    return withdrawal_answer(request, row)

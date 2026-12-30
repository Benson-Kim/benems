from __future__ import annotations

import uuid
from collections.abc import Sequence

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.finance.api import ledger_presenters as show
from apps.finance.api import ledger_schemas as s
from apps.finance.api.common import TAG, WRITES
from apps.finance.selectors import ledger as read
from apps.finance.services import vouchers
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import EmptyRequest
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match


def _voucher_again(
    request: HttpRequest, voucher_id: uuid.UUID, /, status: int = 200, *, is_answer: bool = False, **_: object
) -> JsonResponse:
    view = read.get_voucher(current_user(request), voucher_id, now=timezone.now(), is_answer=is_answer)
    return versioned_response(show.voucher(view), view.row.version, status)


def _drafted(lines: Sequence[s.VoucherLine]) -> list[vouchers.DraftLine]:
    return [
        vouchers.DraftLine(line.account_id, line.currency, line.debit_minor or 0, line.credit_minor or 0)
        for line in lines
    ]


@reads(
    Action.FINANCE_LEDGER_VIEW,
    EndpointSpec(
        "listJournalVouchers",
        "Entries written by hand, newest first.",
        TAG,
        s.VoucherPage,
        query=s.VoucherQuery,
    ),
)
def list_vouchers(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.VoucherQuery)
    page = read.list_vouchers(
        current_user(request),
        status=query.status,
        committee_id=query.committee_id,
        cursor=query.cursor,
        limit=query.limit,
        now=timezone.now(),
    )
    return respond(s.VoucherPage(items=[show.voucher(view) for view in page.items], next_cursor=page.next_cursor))


@reads(
    Action.FINANCE_LEDGER_VIEW,
    EndpointSpec(
        "getJournalVoucher", "One entry written by hand, with its lines.", TAG, s.VoucherResponse, errors=(404,)
    ),
    etag=True,
)
def get_voucher(request: HttpRequest, voucher_id: uuid.UUID) -> JsonResponse:
    return _voucher_again(request, voucher_id)


@writes(
    Action.FINANCE_LEDGER_KEEP,
    EndpointSpec(
        "createJournalVoucher",
        "Draft an entry. It reaches the ledger only once another person approves it.",
        TAG,
        s.VoucherResponse,
        status=201,
        request=s.VoucherCreate,
        errors=(404, 409, 429),
    ),
    recall=_voucher_again,
    limit=WRITES,
)
def create_voucher(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.VoucherCreate)
    row = vouchers.create_voucher(
        current_user(request),
        vouchers.VoucherDetails(
            description=body.description,
            fiscal_period_id=body.fiscal_period_id,
            accounting_date=body.accounting_date,
            lines=_drafted(body.lines),
            committee_id=body.committee_id,
            is_safeguarding_sealed=body.is_safeguarding_sealed,
        ),
        now=timezone.now(),
    )
    return _voucher_again(request, row.pk, 201, is_answer=True)


@writes(
    Action.FINANCE_LEDGER_KEEP,
    EndpointSpec(
        "updateJournalVoucher",
        "Change a draft you prepared.",
        TAG,
        s.VoucherResponse,
        request=s.VoucherPatch,
        errors=(404, 409, 429),
    ),
    recall=_voucher_again,
    versioned=True,
    limit=WRITES,
)
def update_voucher(request: HttpRequest, voucher_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.VoucherPatch)
    vouchers.update_voucher(
        current_user(request),
        voucher_id,
        body.changes(),
        lines=_drafted(body.lines) if body.lines is not None else None,
        expected=if_match(request),
        now=timezone.now(),
    )
    return _voucher_again(request, voucher_id, is_answer=True)


@writes(
    Action.FINANCE_LEDGER_KEEP,
    EndpointSpec(
        "submitJournalVoucher",
        "Send a balanced draft for approval. It can no longer change.",
        TAG,
        s.VoucherResponse,
        request=EmptyRequest,
        errors=(404, 409, 429),
    ),
    recall=_voucher_again,
    versioned=True,
    limit=WRITES,
)
def submit_voucher(request: HttpRequest, voucher_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    vouchers.submit_voucher(current_user(request), voucher_id, expected=if_match(request), now=timezone.now())
    return _voucher_again(request, voucher_id, is_answer=True)


@writes(
    Action.FINANCE_LEDGER_APPROVE,
    EndpointSpec(
        "approveJournalVoucher",
        "Approve a voucher somebody else prepared, which posts it to the ledger for good.",
        TAG,
        s.VoucherResponse,
        request=s.VoucherApproval,
        errors=(404, 409, 429),
    ),
    recall=_voucher_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def approve_voucher(request: HttpRequest, voucher_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.VoucherApproval)
    seen_in = None
    if body.fiscal_period_id is not None and body.accounting_date is not None:
        seen_in = vouchers.SeenIn(body.fiscal_period_id, body.accounting_date)
    vouchers.approve_voucher(
        current_user(request), voucher_id, expected=if_match(request), now=timezone.now(), seen_in=seen_in
    )
    return _voucher_again(request, voucher_id, is_answer=True)


@writes(
    Action.FINANCE_LEDGER_VIEW,
    EndpointSpec(
        "cancelJournalVoucher",
        "Cancel a voucher that has not been posted, for good.",
        TAG,
        s.VoucherResponse,
        request=s.VoucherCancel,
        errors=(404, 409, 429),
    ),
    recall=_voucher_again,
    versioned=True,
    limit=WRITES,
)
def cancel_voucher(request: HttpRequest, voucher_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, s.VoucherCancel).reason
    vouchers.cancel_voucher(current_user(request), voucher_id, reason, expected=if_match(request), now=timezone.now())
    return _voucher_again(request, voucher_id, is_answer=True)


@reads(
    Action.FINANCE_LEDGER_VIEW,
    EndpointSpec(
        "listJournalEntries",
        "Entries of the general ledger, latest accounting date first.",
        TAG,
        s.BatchPage,
        query=s.BatchQuery,
    ),
)
def list_batches(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.BatchQuery)
    page = read.list_batches(
        current_user(request),
        fiscal_period_id=query.fiscal_period_id,
        committee_id=query.committee_id,
        cursor=query.cursor,
        limit=query.limit,
        now=timezone.now(),
    )
    return respond(s.BatchPage(items=[show.batch(view) for view in page.items], next_cursor=page.next_cursor))


@reads(
    Action.FINANCE_LEDGER_VIEW,
    EndpointSpec(
        "getJournalEntry",
        "One entry of the general ledger, and where undoing it would be counted.",
        TAG,
        s.BatchResponse,
        errors=(404,),
    ),
)
def get_batch(request: HttpRequest, batch_id: uuid.UUID) -> JsonResponse:
    return respond(show.batch(read.get_batch(current_user(request), batch_id, now=timezone.now())))


@writes(
    Action.FINANCE_LEDGER_KEEP,
    EndpointSpec(
        "requestJournalEntryReversal",
        "Ask for an entry to be undone. Another person approves the voucher this creates.",
        TAG,
        s.VoucherResponse,
        status=201,
        request=s.ReversalCreate,
        errors=(404, 409, 429),
    ),
    recall=_voucher_again,
    step_up=True,
    limit=WRITES,
)
def reverse_batch(request: HttpRequest, batch_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, s.ReversalCreate).reason
    row = vouchers.request_reversal(current_user(request), batch_id, reason, now=timezone.now())
    return _voucher_again(request, row.pk, 201, is_answer=True)

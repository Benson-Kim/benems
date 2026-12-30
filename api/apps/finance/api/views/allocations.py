from __future__ import annotations

import uuid

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.utils import timezone

from apps.finance.api import presenters as show
from apps.finance.api import schemas as s
from apps.finance.api.common import TAG, WRITES, allocation_answer
from apps.finance.selectors import pages
from apps.finance.services import allocations, student_search
from apps.identity.api.decorators import current_user, rate_limited
from apps.identity.api.endpoints import ArchiveRequest, reads, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import EmptyRequest
from apps.identity.api.views.common import HOUR, requester_key
from apps.identity.domain.policy import Action
from apps.platform.domain.errors import NotFoundError
from apps.platform.http.etag import if_match

SEARCHES_PER_HOUR = 120


def _again(
    request: HttpRequest, kept_id: uuid.UUID | None, /, *, allocation_id: uuid.UUID | None = None, **_: object
) -> JsonResponse:
    """Erasing a student empties the receipts that name their allocations, so the address says which one it was."""
    record_id = kept_id or allocation_id
    if record_id is None:
        raise NotFoundError("Allocation not found.")
    return show.allocation_response(pages.get_allocation(current_user(request), record_id, now=timezone.now()))


@reads(
    Action.FINANCE_VIEW,
    EndpointSpec(
        "listEventAllocations",
        "Money set aside on an event for students, schools and needs, newest first.",
        TAG,
        s.AllocationPage,
        query=s.ArchivableQuery,
        errors=(404,),
    ),
)
def list_allocations(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, s.ArchivableQuery)
    page = pages.list_allocations(
        current_user(request),
        event_id,
        archived=query.archived,
        cursor=query.cursor,
        limit=query.limit,
        now=timezone.now(),
    )
    return respond(s.AllocationPage(items=[show.allocation(row) for row in page.items], next_cursor=page.next_cursor))


@reads(
    Action.ALLOCATION_EDIT,
    EndpointSpec(
        "findAllocationStudents",
        "Current students and schoolchildren whose name holds the text or whose code it is. Every search is recorded.",
        TAG,
        s.StudentChoices,
        query=s.StudentQuery,
        errors=(404, 429),
    ),
)
@rate_limited("finance:student-search", SEARCHES_PER_HOUR, HOUR, requester_key)
def find_students(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, s.StudentQuery)
    found = student_search.find_students(current_user(request), event_id, query.search, now=timezone.now())
    return respond(
        s.StudentChoices(
            items=[
                s.StudentChoice(id=one.beneficiary_id, name=one.name, code=one.code, school=one.school, stage=one.stage)
                for one in found
            ]
        )
    )


@writes(
    Action.ALLOCATION_EDIT,
    EndpointSpec(
        "createEventAllocation",
        "Draft an allocation. Only a current college student or schoolchild can be named.",
        TAG,
        s.AllocationResponse,
        status=201,
        request=s.AllocationCreate,
        errors=(404, 409, 429),
    ),
    recall=_again,
    limit=WRITES,
)
def create_allocation(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.AllocationCreate)
    details = allocations.AllocationDetails(
        recipient=body.recipient.recipient(),
        support_kind=body.support_kind,
        description=body.description,
        currency=body.currency,
        amount_minor=body.amount_minor,
        budget_line_id=body.budget_line_id,
    )
    row = allocations.create_allocation(current_user(request), event_id, details, now=timezone.now())
    return allocation_answer(request, row, 201)


@writes(
    Action.ALLOCATION_EDIT,
    EndpointSpec(
        "updateAllocation",
        "Change a draft. Whoever changes it can no longer approve or pay it.",
        TAG,
        s.AllocationResponse,
        request=s.AllocationPatch,
        errors=(404, 409, 429),
    ),
    recall=_again,
    versioned=True,
    limit=WRITES,
)
def update_allocation(request: HttpRequest, allocation_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.AllocationPatch)
    row = allocations.edit_allocation(
        current_user(request),
        allocation_id,
        body.changes(),
        recipient=body.recipient.recipient() if body.recipient else None,
        expected=if_match(request),
        now=timezone.now(),
    )
    return allocation_answer(request, row)


@writes(
    Action.ALLOCATION_APPROVE,
    EndpointSpec(
        "approveAllocation",
        "Approve a draft that somebody else wrote.",
        TAG,
        s.AllocationResponse,
        request=EmptyRequest,
        errors=(404, 409, 429),
    ),
    recall=_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def approve_allocation(request: HttpRequest, allocation_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    row = allocations.approve_allocation(
        current_user(request), allocation_id, expected=if_match(request), now=timezone.now()
    )
    return allocation_answer(request, row)


@writes(
    Action.ALLOCATION_WITHDRAW_APPROVAL,
    EndpointSpec(
        "withdrawAllocationApproval",
        "Return an approved allocation to draft, with the reason.",
        TAG,
        s.AllocationResponse,
        request=s.AllocationWithdrawApproval,
        errors=(404, 409, 429),
    ),
    recall=_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def withdraw_approval(request: HttpRequest, allocation_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, s.AllocationWithdrawApproval).reason
    row = allocations.withdraw_approval(
        current_user(request), allocation_id, reason, expected=if_match(request), now=timezone.now()
    )
    return allocation_answer(request, row)


@writes(
    Action.ALLOCATION_DISBURSE,
    EndpointSpec(
        "disburseAllocation",
        "Pay an approved allocation out of a fund pool, for good. Its drafters and approver cannot.",
        TAG,
        s.AllocationResponse,
        request=s.AllocationDisburse,
        errors=(404, 409, 429),
    ),
    recall=_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def disburse_allocation(request: HttpRequest, allocation_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.AllocationDisburse)
    row = allocations.disburse_allocation(
        current_user(request),
        allocation_id,
        fund_pool_id=body.fund_pool_id,
        reference=body.reference,
        expected=if_match(request),
        now=timezone.now(),
    )
    return allocation_answer(request, row)


@writes(
    Action.ALLOCATION_ARCHIVE,
    EndpointSpec(
        "archiveAllocation",
        "Archive a draft allocation.",
        TAG,
        s.AllocationResponse,
        request=ArchiveRequest,
        errors=(404, 409, 429),
    ),
    recall=_again,
    versioned=True,
    limit=WRITES,
)
def archive_allocation(request: HttpRequest, allocation_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, ArchiveRequest).reason
    row = allocations.archive_allocation(
        current_user(request), allocation_id, reason, expected=if_match(request), now=timezone.now()
    )
    return allocation_answer(request, row)


@writes(
    Action.ALLOCATION_ARCHIVE,
    EndpointSpec(
        "restoreAllocation",
        "Restore an archived allocation as a draft.",
        TAG,
        s.AllocationResponse,
        request=EmptyRequest,
        errors=(404, 409, 429),
    ),
    recall=_again,
    versioned=True,
    limit=WRITES,
)
def restore_allocation(request: HttpRequest, allocation_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    row = allocations.restore_allocation(
        current_user(request), allocation_id, expected=if_match(request), now=timezone.now()
    )
    return allocation_answer(request, row)


@writes(
    Action.ALLOCATION_DELETE,
    EndpointSpec(
        "deleteAllocation",
        "Permanently delete an archived draft.",
        TAG,
        None,
        status=204,
        errors=(404, 409, 429),
    ),
    recall=_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def delete_allocation(request: HttpRequest, allocation_id: uuid.UUID) -> HttpResponse:
    allocations.delete_allocation(current_user(request), allocation_id, expected=if_match(request), now=timezone.now())
    return HttpResponse(status=204)

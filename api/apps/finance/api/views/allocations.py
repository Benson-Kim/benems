from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse

from apps.finance.api import schemas as s
from apps.finance.api.presenters import allocation_response
from apps.finance.domain.allocations import AllocationStep
from apps.finance.models import MissionAllocation
from apps.finance.selectors import allocations as selectors
from apps.finance.services import allocations
from apps.identity.api.decorators import current_user
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import EmptyRequest
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.api.compose import reads, respond_versioned, writes
from apps.platform.http.etag import if_match
from apps.platform.services.sensitive_reads import guard_sensitive_read


def _guard_named_students(user: AppUser, shown: list[MissionAllocation]) -> None:
    """An allocation that names a student says who receives support, so reading it counts as a sensitive read."""
    named = [allocation.pk for allocation in shown if allocation.beneficiary_id is not None]
    if named:
        guard_sensitive_read(actor_id=user.pk, resource_type="allocation", record_ids=named)


@reads(
    EndpointSpec(
        "listAllocations",
        "The allocations of a mission, newest first.",
        "finance",
        s.AllocationListResponse,
        query=s.AllocationQuery,
        errors=(404,),
    ),
    Action.BUDGET_VIEW,
)
def list_allocations(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    user = current_user(request)
    query = parse_query(request, s.AllocationQuery)
    page = selectors.list_allocations(user, event_id, cursor=query.cursor, limit=query.limit, status=query.status)
    _guard_named_students(user, page.items)
    return respond(
        s.AllocationListResponse(items=[allocation_response(item) for item in page.items], next_cursor=page.next_cursor)
    )


@writes(
    EndpointSpec(
        "createAllocation",
        "Draft an allocation from a mission's budget line. Its author can never approve it.",
        "finance",
        s.AllocationResponse,
        status=201,
        request=s.AllocationCreate,
        errors=(404,),
    ),
    Action.ALLOCATION_EDIT,
    find=selectors.get_allocation,
)
def create_allocation(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.AllocationCreate)
    terms = allocations.Terms(
        budget_line_id=body.budget_line_id,
        amount_minor=body.amount_minor,
        purpose=body.purpose,
        support_kind=body.support_kind,
        recipient_kind=body.recipient_kind,
        beneficiary_id=body.beneficiary_id,
        school_id=body.school_id,
        need=body.need,
        people_count=body.people_count,
    )
    allocation = allocations.create_allocation(current_user(request), event_id, terms)
    return respond_versioned(allocation_response(allocation), allocation.version, status=201)


@reads(
    EndpointSpec("getAllocation", "One allocation.", "finance", s.AllocationResponse, errors=(404,)),
    Action.BUDGET_VIEW,
    etag=True,
)
def get_allocation(request: HttpRequest, allocation_id: uuid.UUID) -> JsonResponse:
    user = current_user(request)
    allocation = selectors.get_allocation(user, allocation_id)
    _guard_named_students(user, [allocation])
    return respond_versioned(allocation_response(allocation), allocation.version)


@writes(
    EndpointSpec(
        "updateAllocation",
        "Change a draft allocation. Whoever changes it joins its contributors and can never approve it.",
        "finance",
        s.AllocationResponse,
        request=s.AllocationUpdate,
        errors=(404,),
    ),
    Action.ALLOCATION_EDIT,
    find=selectors.get_allocation,
    if_match=True,
)
def update_allocation(request: HttpRequest, allocation_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.AllocationUpdate)
    allocation = allocations.edit_allocation(current_user(request), allocation_id, body.changes(), if_match(request))
    return respond_versioned(allocation_response(allocation), allocation.version)


def _step(request: HttpRequest, allocation_id: uuid.UUID, step: AllocationStep, reason: str = "") -> JsonResponse:
    allocation = allocations.take_allocation_step(
        current_user(request), allocation_id, step, if_match=if_match(request), reason=reason
    )
    return respond_versioned(allocation_response(allocation), allocation.version)


@writes(
    EndpointSpec(
        "approveAllocation",
        "Approve a draft and reserve its amount. Refused to everyone who contributed to it.",
        "finance",
        s.AllocationResponse,
        request=EmptyRequest,
        errors=(404,),
    ),
    Action.ALLOCATION_APPROVE,
    find=selectors.get_allocation,
    if_match=True,
    step_up=True,
)
def approve_allocation(request: HttpRequest, allocation_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return _step(request, allocation_id, AllocationStep.APPROVE)


@writes(
    EndpointSpec(
        "payAllocation",
        "Record that an approved allocation was paid in full. Refused to everyone who contributed to it.",
        "finance",
        s.AllocationResponse,
        request=EmptyRequest,
        errors=(404,),
    ),
    Action.ALLOCATION_PAY,
    find=selectors.get_allocation,
    if_match=True,
    step_up=True,
)
def pay_allocation(request: HttpRequest, allocation_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return _step(request, allocation_id, AllocationStep.PAY)


@writes(
    EndpointSpec(
        "reverseAllocation",
        "Reverse an approved or paid allocation and give its money back. Once it is paid, refused to its contributors.",
        "finance",
        s.AllocationResponse,
        request=s.AllocationClose,
        errors=(404,),
    ),
    Action.ALLOCATION_WITHDRAW_APPROVAL,
    find=selectors.get_allocation,
    if_match=True,
    step_up=True,
)
def reverse_allocation(request: HttpRequest, allocation_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.AllocationClose)
    return _step(request, allocation_id, AllocationStep.REVERSE, body.reason)


@writes(
    EndpointSpec(
        "discardAllocation",
        "Close a draft that will not go ahead.",
        "finance",
        s.AllocationResponse,
        request=s.AllocationClose,
        errors=(404,),
    ),
    Action.ALLOCATION_ARCHIVE,
    find=selectors.get_allocation,
    if_match=True,
)
def discard_allocation(request: HttpRequest, allocation_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.AllocationClose)
    return _step(request, allocation_id, AllocationStep.DISCARD, body.reason)

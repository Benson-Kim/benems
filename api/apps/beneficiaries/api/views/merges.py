from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse

from apps.beneficiaries.api import schemas as s
from apps.beneficiaries.models import Beneficiary, BeneficiaryMergeRequest, MergeRequestStatus
from apps.beneficiaries.services import merges
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import disclose, reads, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.domain.policy import Action

TAG = "beneficiary-merges"


def _party(row: Beneficiary) -> s.MergeParty:
    return s.MergeParty(
        id=row.id,
        kh_code=row.kh_code,
        full_name=row.full_name,
        version=row.version,
        has_account=row.user_id is not None,
    )


def _merge(row: BeneficiaryMergeRequest, *, names_asker: bool) -> s.MergeRequestResponse:
    return s.MergeRequestResponse(
        id=row.id,
        status=MergeRequestStatus(row.status),
        source=_party(row.source),
        target=_party(row.target),
        source_version=row.source_version,
        target_version=row.target_version,
        is_stale=row.status == MergeRequestStatus.PENDING and row.is_stale(),
        reason=row.reason,
        requested_by_id=row.requested_by_id,
        requested_by_name=row.requested_by.display_name if names_asker else "",
        decided_by_id=row.approved_by_id,
        decision_note=row.decision_note,
        created_at=row.created_at,
        decided_at=row.decided_at,
    )


def _respond_merge(request: HttpRequest, row: BeneficiaryMergeRequest, status: int = 200) -> JsonResponse:
    return respond(_merge(row, names_asker=merges.may_read_who_asked(current_user(request))), status)


def _read(request: HttpRequest, request_id: uuid.UUID, /, **_: object) -> JsonResponse:
    item = merges.get_merge_request(current_user(request), request_id)
    disclose(request, "beneficiary", sorted([item.source_id, item.target_id]))
    return _respond_merge(request, item)


def _merge_page(request: HttpRequest, beneficiary_id: uuid.UUID | None) -> JsonResponse:
    query = parse_query(request, s.MergeQuery)
    reader = current_user(request)
    page = merges.list_merge_requests(
        reader,
        beneficiary_id=beneficiary_id,
        status=query.status,
        cursor=query.cursor,
        limit=query.limit,
    )
    disclose(request, "beneficiary", sorted({pk for row in page.items for pk in (row.source_id, row.target_id)}))
    names_asker = merges.may_read_who_asked(reader)
    items = [_merge(row, names_asker=names_asker) for row in page.items]
    return respond(s.MergeRequestPage(items=items, next_cursor=page.next_cursor))


@reads(
    Action.BENEFICIARY_VIEW,
    EndpointSpec(
        "listBeneficiaryMergeRequests",
        "Merge requests in your schools, newest first.",
        TAG,
        s.MergeRequestPage,
        query=s.MergeQuery,
    ),
)
def list_merge_requests(request: HttpRequest) -> JsonResponse:
    return _merge_page(request, None)


@reads(
    Action.BENEFICIARY_VIEW,
    EndpointSpec(
        "listMergeRequestsOfBeneficiary",
        "Merge requests that involve this beneficiary, newest first.",
        TAG,
        s.MergeRequestPage,
        query=s.MergeQuery,
        errors=(404,),
    ),
)
def list_merge_requests_of(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    return _merge_page(request, beneficiary_id)


@writes(
    Action.BENEFICIARY_EDIT,
    EndpointSpec(
        "requestBeneficiaryMerge",
        "Ask for this duplicate to be merged into another record. Someone else must approve it.",
        TAG,
        s.MergeRequestResponse,
        status=201,
        request=s.MergeRequestCreate,
        errors=(404, 409, 412),
    ),
    recall=_read,
)
def request_merge(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.MergeRequestCreate)
    item = merges.request_merge(
        current_user(request),
        beneficiary_id,
        body.target_id,
        source_version=body.source_version,
        target_version=body.target_version,
        reason=body.reason,
    )
    return _respond_merge(request, item, 201)


@writes(
    Action.BENEFICIARY_DECIDE_MERGE,
    EndpointSpec(
        "approveBeneficiaryMerge",
        "Merge the duplicate into the other record. The requester cannot approve it, and moving a linked account "
        "also takes the authority to link accounts.",
        TAG,
        s.MergeRequestResponse,
        request=s.MergeApproval,
        errors=(404, 409),
    ),
    recall=_read,
    step_up=True,
)
def approve_merge(request: HttpRequest, request_id: uuid.UUID) -> JsonResponse:
    note = parse_body(request, s.MergeApproval).note
    return _respond_merge(request, merges.approve_merge(current_user(request), request_id, note=note))


@writes(
    Action.BENEFICIARY_DECIDE_MERGE,
    EndpointSpec(
        "rejectBeneficiaryMerge",
        "Refuse a merge with a reason. The requester cannot decide it.",
        TAG,
        s.MergeRequestResponse,
        request=s.MergeRejection,
        errors=(404, 409),
    ),
    recall=_read,
)
def reject_merge(request: HttpRequest, request_id: uuid.UUID) -> JsonResponse:
    note = parse_body(request, s.MergeRejection).note
    return _respond_merge(request, merges.reject_merge(current_user(request), request_id, note))

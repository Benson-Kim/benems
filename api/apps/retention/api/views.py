from __future__ import annotations

import uuid
from typing import cast

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import (
    current_user,
    idempotent_endpoint,
    require_authenticated,
    require_policy,
    require_step_up_mfa,
)
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.api.schemas import EmptyRequest, PageQuery
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.services.paging import Page
from apps.retention.api import schemas as s
from apps.retention.models import AccountRelease, ErasureRequest, LegalHold
from apps.retention.services import erasure, legal_holds, releases
from apps.retention.services.held_erasures import HOLD_REASON


def _page(request: HttpRequest) -> Page:
    query = parse_query(request, PageQuery)
    return Page(offset=query.offset, limit=query.limit)


def _erasure(item: ErasureRequest) -> s.ErasureResponse:
    return s.ErasureResponse(
        id=item.id,
        subject_kind=item.subject_kind,
        subject_id=item.subject_id,
        reason=item.reason,
        status=cast(s.ErasureStatus, item.status),
        status_reason=HOLD_REASON if item.status == ErasureRequest.Status.BLOCKED_BY_LEGAL_HOLD else "",
        requested_by_id=item.requested_by_id,
        decided_by_id=item.decided_by_id,
        created_at=item.created_at,
        decided_at=item.decided_at,
        completed_at=item.completed_at,
    )


def _hold(actor: AppUser, item: LegalHold) -> s.LegalHoldResponse:
    return s.LegalHoldResponse(
        id=item.id,
        subject_kind=item.subject_kind,
        subject_id=item.subject_id,
        reason=legal_holds.visible_reason(actor, item, now=timezone.now()),
        placed_by_id=legal_holds.visible_placer_id(actor, item),
        placed_at=item.placed_at,
        released_by_id=item.released_by_id,
        released_at=item.released_at,
    )


def _release(item: AccountRelease) -> s.AccountReleaseResponse:
    return s.AccountReleaseResponse(
        id=item.id,
        user_id=item.user_id,
        reason=item.reason,
        status=cast(s.ReleaseStatus, item.status_at(timezone.now())),
        requested_by_id=item.requested_by_id,
        decided_by_id=item.decided_by_id,
        created_at=item.created_at,
        expires_at=item.expires_at,
        after_review=item.after_review,
        decided_at=item.decided_at,
    )


@endpoint(
    EndpointSpec("listErasures", "Erasure requests, newest first.", "retention", s.ErasureListResponse, query=PageQuery)
)
@require_authenticated
@require_policy(Action.ERASURE_REQUEST)
def list_erasures(request: HttpRequest) -> JsonResponse:
    page = erasure.list_erasures(current_user(request), _page(request), now=timezone.now())
    return respond(s.ErasureListResponse(items=[_erasure(item) for item in page.items], next_offset=page.next_offset))


@endpoint(
    EndpointSpec(
        "requestErasure",
        "Ask for a person's data to be erased. Another person must approve it.",
        "retention",
        s.ErasureResponse,
        status=201,
        request=s.SubjectRequest,
        errors=(404,),
    )
)
@require_authenticated
@require_policy(Action.ERASURE_REQUEST)
@require_step_up_mfa()
@idempotent_endpoint
def request_erasure(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.SubjectRequest)
    item = erasure.request_erasure(
        current_user(request), body.subject_kind, body.subject_id, body.reason, now=timezone.now()
    )
    return respond(_erasure(item), status=201)


def _decide_erasure(request: HttpRequest, erasure_id: uuid.UUID, *, approve: bool) -> JsonResponse:
    parse_body(request, EmptyRequest)
    item = erasure.decide_erasure(current_user(request), erasure_id, approve=approve, now=timezone.now())
    return respond(_erasure(item))


@endpoint(
    EndpointSpec(
        "approveErasure",
        "Approve an erasure. A scheduled task carries it out soon after; it cannot be undone.",
        "retention",
        s.ErasureResponse,
        request=EmptyRequest,
        errors=(404,),
    )
)
@require_authenticated
@require_policy(Action.ERASURE_DECIDE)
@require_step_up_mfa()
@idempotent_endpoint
def approve_erasure(request: HttpRequest, erasure_id: uuid.UUID) -> JsonResponse:
    return _decide_erasure(request, erasure_id, approve=True)


@endpoint(
    EndpointSpec(
        "rejectErasure",
        "Reject an erasure request.",
        "retention",
        s.ErasureResponse,
        request=EmptyRequest,
        errors=(404,),
    )
)
@require_authenticated
@require_policy(Action.ERASURE_DECIDE)
@require_step_up_mfa()
@idempotent_endpoint
def reject_erasure(request: HttpRequest, erasure_id: uuid.UUID) -> JsonResponse:
    return _decide_erasure(request, erasure_id, approve=False)


@endpoint(
    EndpointSpec(
        "listLegalHolds",
        "Legal holds, newest first. A reason is empty for people who may not read it.",
        "retention",
        s.LegalHoldListResponse,
        query=PageQuery,
    )
)
@require_authenticated
@require_policy(Action.LEGAL_HOLD_MANAGE)
def list_legal_holds(request: HttpRequest) -> JsonResponse:
    actor = current_user(request)
    page = legal_holds.list_holds(actor, _page(request), now=timezone.now())
    return respond(
        s.LegalHoldListResponse(items=[_hold(actor, item) for item in page.items], next_offset=page.next_offset)
    )


@endpoint(
    EndpointSpec(
        "placeLegalHold",
        "Stop anything about a person from being erased.",
        "retention",
        s.LegalHoldResponse,
        status=201,
        request=s.SubjectRequest,
        errors=(404,),
    )
)
@require_authenticated
@require_policy(Action.LEGAL_HOLD_MANAGE)
@require_step_up_mfa()
@idempotent_endpoint
def place_legal_hold(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.SubjectRequest)
    actor = current_user(request)
    item = legal_holds.place_hold(actor, body.subject_kind, body.subject_id, body.reason, now=timezone.now())
    return respond(_hold(actor, item), status=201)


@endpoint(
    EndpointSpec(
        "releaseLegalHold",
        "End a legal hold.",
        "retention",
        s.LegalHoldResponse,
        request=EmptyRequest,
        errors=(404,),
    )
)
@require_authenticated
@require_policy(Action.LEGAL_HOLD_MANAGE)
@require_step_up_mfa()
@idempotent_endpoint
def release_legal_hold(request: HttpRequest, hold_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    actor = current_user(request)
    return respond(_hold(actor, legal_holds.release_hold(actor, hold_id, now=timezone.now())))


@endpoint(
    EndpointSpec(
        "listAccountReleases",
        "Requests to reopen closed accounts, newest first.",
        "retention",
        s.AccountReleaseListResponse,
        query=PageQuery,
    )
)
@require_authenticated
@require_policy(Action.ACCOUNT_RELEASE)
def list_account_releases(request: HttpRequest) -> JsonResponse:
    page = releases.list_releases(current_user(request), _page(request), now=timezone.now())
    return respond(
        s.AccountReleaseListResponse(items=[_release(item) for item in page.items], next_offset=page.next_offset)
    )


@endpoint(
    EndpointSpec(
        "requestAccountRelease",
        "Ask to reopen an account closed for review. A second custodian must approve it.",
        "retention",
        s.AccountReleaseResponse,
        status=201,
        request=s.AccountReleaseCreate,
        errors=(404,),
    )
)
@require_authenticated
@require_policy(Action.ACCOUNT_RELEASE)
@require_step_up_mfa()
@idempotent_endpoint
def request_account_release(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.AccountReleaseCreate)
    item = releases.request_release(
        current_user(request), body.user_id, body.reason, now=timezone.now(), after_review=body.after_review
    )
    return respond(_release(item), status=201)


def _decide_release(request: HttpRequest, release_id: uuid.UUID, *, approve: bool) -> JsonResponse:
    parse_body(request, EmptyRequest)
    item = releases.decide_release(current_user(request), release_id, approve=approve, now=timezone.now())
    return respond(_release(item))


@endpoint(
    EndpointSpec(
        "approveAccountRelease",
        "Reopen the account. Its holder must then set a new password.",
        "retention",
        s.AccountReleaseResponse,
        request=EmptyRequest,
        errors=(404,),
    )
)
@require_authenticated
@require_policy(Action.ACCOUNT_RELEASE)
@require_step_up_mfa()
@idempotent_endpoint
def approve_account_release(request: HttpRequest, release_id: uuid.UUID) -> JsonResponse:
    return _decide_release(request, release_id, approve=True)


@endpoint(
    EndpointSpec(
        "rejectAccountRelease",
        "Keep the account closed.",
        "retention",
        s.AccountReleaseResponse,
        request=EmptyRequest,
        errors=(404,),
    )
)
@require_authenticated
@require_policy(Action.ACCOUNT_RELEASE)
@require_step_up_mfa()
@idempotent_endpoint
def reject_account_release(request: HttpRequest, release_id: uuid.UUID) -> JsonResponse:
    return _decide_release(request, release_id, approve=False)

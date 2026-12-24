"""Recovery of accounts that lost their authenticators."""

from __future__ import annotations

import uuid
from typing import cast

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api import schemas as s
from apps.identity.api.decorators import (
    current_user,
    idempotent_endpoint,
    require_authenticated,
    require_policy,
    require_step_up_mfa,
)
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, respond
from apps.identity.api.views.common import page_of
from apps.identity.domain.policy import Action
from apps.identity.models import MfaRecoveryRequest
from apps.identity.services import recovery


def recovery_response(item: MfaRecoveryRequest) -> s.RecoveryResponse:
    return s.RecoveryResponse(
        id=item.id,
        user_id=item.user_id,
        requested_by_id=item.requested_by_id,
        approved_by_id=item.approved_by_id,
        status=cast(s.RecoveryStatus, item.status_at(timezone.now())),
        reason=item.reason,
        created_at=item.created_at,
        expires_at=item.expires_at,
        decided_at=item.decided_at,
        completed_at=item.completed_at,
    )


@endpoint(
    EndpointSpec(
        "listMfaRecoveries",
        "MFA recovery requests, newest first.",
        "mfa-recovery",
        s.RecoveryListResponse,
        query=s.PageQuery,
    )
)
@require_authenticated
@require_policy(Action.MFA_RECOVERY_REQUEST)
def list_recoveries(request: HttpRequest) -> JsonResponse:
    page = recovery.list_mfa_recoveries(current_user(request), page_of(request))
    return respond(
        s.RecoveryListResponse(
            items=[recovery_response(item) for item in page.items],
            next_offset=page.next_offset,
        )
    )


@endpoint(
    EndpointSpec(
        "createMfaRecovery",
        "Open an MFA recovery for an account; a second administrator must approve it.",
        "mfa-recovery",
        s.RecoveryResponse,
        status=201,
        request=s.RecoveryCreate,
        errors=(404, 409),
    )
)
@require_authenticated
@require_policy(Action.MFA_RECOVERY_REQUEST)
@require_step_up_mfa()
@idempotent_endpoint
def create_recovery(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.RecoveryCreate)
    item = recovery.request_mfa_recovery(current_user(request), body.user_id, body.reason)
    return respond(recovery_response(item), status=201)


@endpoint(
    EndpointSpec(
        "approveMfaRecovery",
        "Approve and carry out a recovery: authenticators are removed and every session ends.",
        "mfa-recovery",
        s.RecoveryResponse,
        request=s.EmptyRequest,
        errors=(404, 409),
    )
)
@require_authenticated
@require_policy(Action.MFA_RECOVERY_DECIDE)
@require_step_up_mfa()
@idempotent_endpoint
def approve_recovery(request: HttpRequest, request_id: uuid.UUID) -> JsonResponse:
    parse_body(request, s.EmptyRequest)
    return respond(recovery_response(recovery.approve_and_complete_mfa_recovery(current_user(request), request_id)))


@endpoint(
    EndpointSpec(
        "rejectMfaRecovery",
        "Reject a pending recovery.",
        "mfa-recovery",
        s.RecoveryResponse,
        request=s.EmptyRequest,
        errors=(404, 409),
    )
)
@require_authenticated
@require_policy(Action.MFA_RECOVERY_DECIDE)
@require_step_up_mfa()
@idempotent_endpoint
def reject_recovery(request: HttpRequest, request_id: uuid.UUID) -> JsonResponse:
    parse_body(request, s.EmptyRequest)
    return respond(recovery_response(recovery.reject_mfa_recovery(current_user(request), request_id)))

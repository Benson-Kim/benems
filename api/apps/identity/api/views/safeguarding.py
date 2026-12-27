"""Appointing people to safeguarding work, which takes two custodians."""

from __future__ import annotations

import uuid
from typing import cast

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api import schemas as s
from apps.identity.api.decorators import current_user, require_authenticated, require_policy
from apps.identity.api.endpoints import writes
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, respond
from apps.identity.api.views.common import page_of
from apps.identity.domain.policy import Action
from apps.identity.domain.roles import SafeguardingClearance, ScopeType
from apps.identity.models import SafeguardingAppointmentApproval
from apps.identity.services import safeguarding_custody

TAG = "safeguarding-appointments"


def _response(item: SafeguardingAppointmentApproval) -> s.SafeguardingAppointmentResponse:
    return s.SafeguardingAppointmentResponse(
        id=item.pk,
        target_user_id=item.target_user_id,
        scope_type=ScopeType(item.scope_type),
        scope_id=item.scope_id,
        clearance=SafeguardingClearance(item.clearance_code),
        vetting_reference=item.vetting_reference,
        reason=item.reason,
        decision_note=item.decision_note,
        proposed_by_id=item.proposed_by_id,
        approved_by_id=item.approved_by_id,
        status=cast(s.SafeguardingAppointmentStatus, item.status_at(timezone.now())),
        created_at=item.created_at,
        expires_at=item.expires_at,
        decided_at=item.decided_at,
    )


def _read(request: HttpRequest, appointment_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return respond(_response(safeguarding_custody.get_appointment(current_user(request), appointment_id)))


@endpoint(
    EndpointSpec(
        "listSafeguardingAppointments",
        "Safeguarding appointments, newest first.",
        TAG,
        s.SafeguardingAppointmentListResponse,
        query=s.PageQuery,
    )
)
@require_authenticated
@require_policy(Action.SAFEGUARDING_PROPOSE)
def list_appointments(request: HttpRequest) -> JsonResponse:
    page = safeguarding_custody.list_appointments(current_user(request), page_of(request))
    return respond(
        s.SafeguardingAppointmentListResponse(
            items=[_response(item) for item in page.items], next_offset=page.next_offset
        )
    )


@writes(
    Action.SAFEGUARDING_PROPOSE,
    EndpointSpec(
        "proposeSafeguardingAppointment",
        "Propose someone for safeguarding work; a second custodian must approve it.",
        TAG,
        s.SafeguardingAppointmentResponse,
        status=201,
        request=s.SafeguardingAppointmentCreate,
        errors=(404, 409),
    ),
    recall=_read,
    step_up=True,
)
def propose_appointment(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.SafeguardingAppointmentCreate)
    item = safeguarding_custody.propose_appointment(
        current_user(request), safeguarding_custody.AppointmentRequest(**dict(body))
    )
    return respond(_response(item), status=201)


@writes(
    Action.SAFEGUARDING_APPROVE,
    EndpointSpec(
        "approveSafeguardingAppointment",
        "Approve an appointment. One of the two custodians can then assign the access.",
        TAG,
        s.SafeguardingAppointmentResponse,
        request=s.DecisionRequest,
        errors=(404, 409),
    ),
    recall=_read,
    step_up=True,
)
def approve_appointment(request: HttpRequest, appointment_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.DecisionRequest)
    return respond(
        _response(safeguarding_custody.approve_appointment(current_user(request), appointment_id, body.note))
    )


@writes(
    Action.SAFEGUARDING_APPROVE,
    EndpointSpec(
        "rejectSafeguardingAppointment",
        "Turn a proposed appointment down.",
        TAG,
        s.SafeguardingAppointmentResponse,
        request=s.DecisionRequest,
        errors=(404, 409),
    ),
    recall=_read,
    step_up=True,
)
def reject_appointment(request: HttpRequest, appointment_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.DecisionRequest)
    return respond(_response(safeguarding_custody.reject_appointment(current_user(request), appointment_id, body.note)))

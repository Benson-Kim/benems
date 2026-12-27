"""Appointing someone to safeguarding work takes three people: the one appointed and two custodians who agree.

An approved appointment gives no access by itself. One of the two custodians then assigns the role through
``services.grants``, which uses the appointment up.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.identity.domain.policy import Action, AuthorizationContext, PolicyDecision
from apps.identity.domain.roles import SafeguardingClearance, ScopeType, SensitivityTier
from apps.identity.models import AppUser, SafeguardingAppointmentApproval
from apps.identity.services import custody
from apps.identity.services.authorization import acting_role, authorize, require_current
from apps.identity.services.compartments import in_own_compartment
from apps.identity.services.locking import lock_accounts
from apps.identity.services.place_rules import names_no_hidden_place
from apps.identity.services.scopes import hold_scope, resolve_scope
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.paging import OffsetPage, Page
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

APPOINTMENT_TTL = timedelta(days=14)
Status = SafeguardingAppointmentApproval.Status
NO_APPOINTMENT = (
    "Safeguarding access needs an approved appointment. Ask two custodians to propose and approve it first."
)


@dataclass(frozen=True, slots=True)
class AppointmentRequest:
    target_user_id: uuid.UUID
    scope_type: ScopeType
    clearance: SafeguardingClearance
    vetting_reference: str
    reason: str
    scope_id: uuid.UUID | None = None


def _audit(action: str, item: SafeguardingAppointmentApproval, actor: AppUser, decision: PolicyDecision) -> None:
    record_audit_event(
        action=action,
        resource_type="safeguarding_appointment",
        resource_id=str(item.pk),
        outcome="success",
        actor_id=actor.pk,
        actor_role=acting_role(decision),
        policy_id=decision.policy_id,
        metadata={
            "user_id": str(item.target_user_id),
            "scope_type": item.scope_type,
            "status": item.status,
            "sensitivity": SensitivityTier.SAFEGUARDING.value,
        },
    )


def _expire_open(target: AppUser, request: AppointmentRequest, now: datetime) -> None:
    SafeguardingAppointmentApproval.objects.filter(
        target_user=target,
        scope_type=request.scope_type.value,
        scope_id=request.scope_id,
        status__in=[Status.PENDING, Status.APPROVED],
        expires_at__lte=now,
    ).update(status=Status.EXPIRED)


@in_own_compartment
def propose_appointment(
    actor: AppUser, request: AppointmentRequest, *, now: datetime | None = None
) -> SafeguardingAppointmentApproval:
    now = now or timezone.now()
    if request.target_user_id == actor.pk:
        raise PermissionDeniedError(
            "You cannot propose yourself for safeguarding work.", details={"policy_id": "pol.no-self-grant"}
        )
    if not request.vetting_reference.strip() or not request.reason.strip():
        raise ValidationError("Give the vetting reference and a reason.")
    with rls_transaction(SYSTEM_CONTEXT):
        accounts = lock_accounts(actor.pk, request.target_user_id)
        proposer = require_current(actor, accounts.get(actor.pk))
        decision = authorize(proposer, Action.SAFEGUARDING_PROPOSE, AuthorizationContext(now=now))
        target = accounts.get(request.target_user_id)
        if target is None:
            raise NotFoundError("User not found.")
        if target.access_refusal() is not None:
            raise ConflictError("This account is disabled.")
        if request.scope_type != ScopeType.ORGANIZATION and request.scope_id is None:
            raise ValidationError("Safeguarding access in one place needs a registered scope; send its scope_id.")
        hold_scope(request.scope_id)
        resolve_scope(request.scope_type, request.scope_id, "")
        assert_lock_rank(LockRank.GRANTS_DEVICES_RULES, "safeguarding appointments")
        _expire_open(target, request, now)
        try:
            with transaction.atomic():
                item = SafeguardingAppointmentApproval.objects.create(
                    target_user=target,
                    scope_type=request.scope_type.value,
                    scope_id=request.scope_id,
                    clearance_code=request.clearance.value,
                    vetting_reference=request.vetting_reference.strip(),
                    reason=request.reason.strip(),
                    proposed_by=proposer,
                    created_at=now,
                    expires_at=now + APPOINTMENT_TTL,
                )
        except IntegrityError:
            raise ConflictError("This person already has an open safeguarding appointment here.") from None
        enqueue_outbox_event("identity.safeguarding_proposed", {"appointment_id": str(item.pk)})
        _audit("safeguarding_appointment.propose", item, proposer, decision)
    return item


def _decide(
    actor: AppUser, appointment_id: uuid.UUID, status: SafeguardingAppointmentApproval.Status, note: str, now: datetime
) -> SafeguardingAppointmentApproval:
    with rls_transaction(SYSTEM_CONTEXT):
        people = (
            SafeguardingAppointmentApproval.objects.filter(pk=appointment_id)
            .values_list("target_user_id", "proposed_by_id")
            .first()
        )
        if people is None:
            raise NotFoundError("Safeguarding appointment not found.")
        target_id, proposer_id = people
        accounts = lock_accounts(actor.pk, target_id, proposer_id)
        decider = require_current(actor, accounts.get(actor.pk))
        decision = authorize(
            decider,
            Action.SAFEGUARDING_APPROVE,
            AuthorizationContext(
                now=now,
                sensitivity=SensitivityTier.SAFEGUARDING,
                disallow_actor_ids=frozenset({str(target_id), str(proposer_id)}),
            ),
        )
        proposer = accounts[proposer_id]
        custody.require_still_trusted(proposer)
        custody.require_independent(
            decider, Action.SAFEGUARDING_APPROVE, proposer, Action.SAFEGUARDING_PROPOSE, now=now
        )
        if status == Status.APPROVED and accounts[target_id].access_refusal() is not None:
            raise ConflictError("This account is disabled.")
        assert_lock_rank(LockRank.GRANTS_DEVICES_RULES, "safeguarding appointments")
        item = SafeguardingAppointmentApproval.objects.select_for_update().get(pk=appointment_id)
        item.decide(decider, status, note.strip(), now)
        enqueue_outbox_event(f"identity.safeguarding_{status.value}", {"appointment_id": str(item.pk)})
        _audit(f"safeguarding_appointment.{status.value}", item, decider, decision)
    return item


@in_own_compartment
def approve_appointment(
    actor: AppUser, appointment_id: uuid.UUID, note: str, *, now: datetime | None = None
) -> SafeguardingAppointmentApproval:
    return _decide(actor, appointment_id, Status.APPROVED, note, now or timezone.now())


@in_own_compartment
def reject_appointment(
    actor: AppUser, appointment_id: uuid.UUID, note: str, *, now: datetime | None = None
) -> SafeguardingAppointmentApproval:
    return _decide(actor, appointment_id, Status.REJECTED, note, now or timezone.now())


def _known_appointments(actor: AppUser, now: datetime) -> Q:
    """Someone who may not know of a place still sees what they proposed there themselves."""
    return names_no_hidden_place(actor, now) | Q(proposed_by=actor)


@in_own_compartment
def list_appointments(
    actor: AppUser, page: Page, *, now: datetime | None = None
) -> OffsetPage[SafeguardingAppointmentApproval]:
    now = now or timezone.now()
    authorize(actor, Action.SAFEGUARDING_PROPOSE, AuthorizationContext(now=now))
    known = _known_appointments(actor, now)
    with rls_transaction(SYSTEM_CONTEXT):
        return page.of(SafeguardingAppointmentApproval.objects.filter(known).order_by("-created_at", "-id"))


@in_own_compartment
def get_appointment(
    actor: AppUser, appointment_id: uuid.UUID, *, now: datetime | None = None
) -> SafeguardingAppointmentApproval:
    now = now or timezone.now()
    authorize(actor, Action.SAFEGUARDING_PROPOSE, AuthorizationContext(now=now))
    known = _known_appointments(actor, now)
    with rls_transaction(SYSTEM_CONTEXT):
        item = SafeguardingAppointmentApproval.objects.filter(known, pk=appointment_id).first()
    if item is None:
        raise NotFoundError("Safeguarding appointment not found.")
    return item


def hold_approved_appointment(
    target: AppUser,
    clearance: SafeguardingClearance,
    scope_type: ScopeType,
    scope_id: uuid.UUID | None,
    custodian: AppUser,
    now: datetime,
) -> SafeguardingAppointmentApproval:
    """The approved appointment this access uses up, locked. Only one of its two custodians may use it.

    Call inside a system transaction that also makes the grant."""
    assert_lock_rank(LockRank.GRANTS_DEVICES_RULES, "safeguarding appointments")
    item = (
        SafeguardingAppointmentApproval.objects.select_for_update()
        .filter(
            target_user=target,
            scope_type=scope_type.value,
            scope_id=scope_id,
            clearance_code=clearance.value,
            status=Status.APPROVED,
            expires_at__gt=now,
        )
        .first()
    )
    if item is None:
        raise ConflictError(NO_APPOINTMENT)
    if custodian.pk not in (item.proposed_by_id, item.approved_by_id):
        raise PermissionDeniedError(
            "Only the people who agreed this safeguarding appointment can carry it out.",
            details={"policy_id": "pol.safeguarding.custodian"},
        )
    return item

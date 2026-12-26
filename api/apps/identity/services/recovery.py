"""MFA recovery under dual control: the approver is neither the requester nor the account holder."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from allauth.mfa.models import Authenticator
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.identity.domain.policy import Action, AuthorizationContext, PolicyDecision
from apps.identity.models import AppUser, MfaRecoveryRequest
from apps.identity.services.authorization import acting_role, authorize, has_privileged_role, require_current
from apps.identity.services.compartments import in_own_compartment
from apps.identity.services.locking import lock_accounts
from apps.identity.services.restore import record_tombstone
from apps.identity.services.sessions import revoke_all_sessions
from apps.platform.domain.errors import ConflictError, NotFoundError, ValidationError
from apps.platform.models import RestoreTombstone
from apps.platform.services.audit import record_audit_event
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.paging import OffsetPage, Page
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

RECOVERY_TTL = timedelta(hours=24)
Status = MfaRecoveryRequest.Status


@dataclass(frozen=True, slots=True)
class _Decision:
    """An authorized decision on a recovery request, with the request and both accounts locked."""

    actor: AppUser
    user: AppUser
    recovery: MfaRecoveryRequest
    policy: PolicyDecision

    def audit(self, action: str, **metadata: object) -> None:
        record_audit_event(
            action=action,
            resource_type="mfa_recovery",
            resource_id=str(self.recovery.pk),
            outcome="success",
            actor_id=self.actor.pk,
            actor_role=acting_role(self.policy),
            policy_id=self.policy.policy_id,
            metadata={"user_id": str(self.user.pk), "status": self.recovery.status} | metadata,
        )


def _require_usable(user: AppUser) -> None:
    if user.access_refusal() is not None:
        raise ConflictError("This account is disabled or awaiting review; its MFA cannot be recovered.")


def _authorize_target(actor: AppUser, user: AppUser, now: datetime, disallowed: frozenset[str]) -> None:
    """Resetting a privileged account's MFA is privileged access management: only a System Admin may."""
    if has_privileged_role(user, now):
        authorize(actor, Action.ACCESS_GRANT_PRIVILEGED, AuthorizationContext(now=now, disallow_actor_ids=disallowed))


@in_own_compartment
def request_mfa_recovery(
    actor: AppUser, user_id: uuid.UUID, reason: str, *, now: datetime | None = None
) -> MfaRecoveryRequest:
    now = now or timezone.now()
    if not reason.strip():
        raise ValidationError("A reason is required.")
    with rls_transaction(SYSTEM_CONTEXT):
        accounts = lock_accounts(actor.pk, user_id)
        requester = require_current(actor, accounts.get(actor.pk))
        policy = authorize(requester, Action.MFA_RECOVERY_REQUEST, AuthorizationContext(now=now))
        user = accounts.get(user_id)
        if user is None:
            raise NotFoundError("User not found.")
        _authorize_target(requester, user, now, frozenset({str(user.pk)}))
        _require_usable(user)
        MfaRecoveryRequest.objects.filter(user=user, status=Status.PENDING, expires_at__lte=now).update(
            status=Status.EXPIRED, decided_at=now
        )
        try:
            with transaction.atomic():
                recovery = MfaRecoveryRequest.objects.create(
                    user=user,
                    requested_by=requester,
                    reason=reason.strip(),
                    created_at=now,
                    expires_at=now + RECOVERY_TTL,
                )
        except IntegrityError:
            raise ConflictError("This account already has a pending MFA recovery.") from None
        enqueue_outbox_event("identity.mfa_recovery_requested", {"request_id": str(recovery.pk)})
        _Decision(requester, user, recovery, policy).audit("mfa_recovery.request")
    return recovery


def _decide(
    actor: AppUser, request_id: uuid.UUID, now: datetime, *, expected: str, disallow_requester: bool
) -> _Decision:
    """Lock and authorize. Call inside a system transaction, before any other lock."""
    user_id = MfaRecoveryRequest.objects.filter(pk=request_id).values_list("user_id", flat=True).first()
    if user_id is None:
        raise NotFoundError("Recovery request not found.")
    accounts = lock_accounts(actor.pk, user_id)
    decider = require_current(actor, accounts.get(actor.pk))
    recovery = MfaRecoveryRequest.objects.select_for_update().get(pk=request_id)
    disallowed = frozenset({str(user_id)} | ({str(recovery.requested_by_id)} if disallow_requester else set()))
    policy = authorize(
        decider, Action.MFA_RECOVERY_DECIDE, AuthorizationContext(now=now, disallow_actor_ids=disallowed)
    )
    user = accounts[user_id]
    _authorize_target(decider, user, now, disallowed)
    status = recovery.status_at(now)
    if status != expected:
        raise ConflictError(f"This recovery request is {status}.")
    return _Decision(decider, user, recovery, policy)


def _approve(decision: _Decision, now: datetime) -> None:
    _require_usable(decision.user)
    recovery = decision.recovery
    recovery.status = Status.APPROVED
    recovery.approved_by = decision.actor
    recovery.decided_at = now
    recovery.save(update_fields=["status", "approved_by", "decided_at"])


def _complete(decision: _Decision, now: datetime) -> dict[str, object]:
    """Remove the account's authenticators so it must enrol again, end every session it has, and
    retire its password: whoever holds the old password must not be the one who enrols next. The
    holder sets a new password through the emailed reset link, which proves control of the mailbox."""
    user, recovery = decision.user, decision.recovery
    _require_usable(user)
    removed, _ = Authenticator.objects.filter(user=user).delete()
    user.set_mfa_enrolled(False, now)
    user.set_unusable_password()
    user.save(update_fields=["password", "updated_at"])
    user.bump_authorization_revision()
    revoked = revoke_all_sessions(user, "mfa_recovery", now=now)
    record_tombstone(RestoreTombstone.ControlType.MFA_RESET, user.pk, "MFA recovery completed", now=now)
    recovery.status = Status.COMPLETED
    recovery.completed_at = now
    recovery.save(update_fields=["status", "completed_at"])
    enqueue_outbox_event("identity.mfa_recovery_completed", {"request_id": str(recovery.pk), "user_id": str(user.pk)})
    enqueue_outbox_event("identity.password_reset_required", {"user_id": str(user.pk), "email": user.email})
    return {"authenticators_removed": removed, "sessions_revoked": revoked}


@in_own_compartment
def approve_mfa_recovery(actor: AppUser, request_id: uuid.UUID, *, now: datetime | None = None) -> MfaRecoveryRequest:
    now = now or timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        decision = _decide(actor, request_id, now, expected=Status.PENDING, disallow_requester=True)
        _approve(decision, now)
        decision.audit("mfa_recovery.approve")
    return decision.recovery


@in_own_compartment
def reject_mfa_recovery(actor: AppUser, request_id: uuid.UUID, *, now: datetime | None = None) -> MfaRecoveryRequest:
    now = now or timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        decision = _decide(actor, request_id, now, expected=Status.PENDING, disallow_requester=False)
        decision.recovery.status = Status.REJECTED
        decision.recovery.decided_at = now
        decision.recovery.save(update_fields=["status", "decided_at"])
        decision.audit("mfa_recovery.reject")
    return decision.recovery


@in_own_compartment
def complete_mfa_recovery(actor: AppUser, request_id: uuid.UUID, *, now: datetime | None = None) -> MfaRecoveryRequest:
    now = now or timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        decision = _decide(actor, request_id, now, expected=Status.APPROVED, disallow_requester=False)
        outcome = _complete(decision, now)
        decision.audit("mfa_recovery.complete", **outcome)
    return decision.recovery


@in_own_compartment
def approve_and_complete_mfa_recovery(
    actor: AppUser, request_id: uuid.UUID, *, now: datetime | None = None
) -> MfaRecoveryRequest:
    """The second administrator's approval resets the account at once, in one transaction."""
    now = now or timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        decision = _decide(actor, request_id, now, expected=Status.PENDING, disallow_requester=True)
        _approve(decision, now)
        outcome = _complete(decision, now)
        decision.audit("mfa_recovery.approve", status=Status.APPROVED.value)
        decision.audit("mfa_recovery.complete", **outcome)
    return decision.recovery


@in_own_compartment
def list_mfa_recoveries(actor: AppUser, page: Page, *, now: datetime | None = None) -> OffsetPage[MfaRecoveryRequest]:
    authorize(actor, Action.MFA_RECOVERY_REQUEST, AuthorizationContext(now=now or timezone.now()))
    with rls_transaction(SYSTEM_CONTEXT):
        return page.of(MfaRecoveryRequest.objects.order_by("-created_at", "-id"))

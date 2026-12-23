"""MFA recovery under dual control: the approver is neither the requester nor the account holder."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from allauth.mfa.models import Authenticator
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.identity.domain.policy import Action, AuthorizationContext
from apps.identity.models import AppUser, MfaRecoveryRequest
from apps.identity.services.authorization import acting_role, authorize, has_privileged_role
from apps.identity.services.paging import Page
from apps.identity.services.restore import record_tombstone
from apps.identity.services.sessions import revoke_all_sessions
from apps.platform.domain.errors import ConflictError, NotFoundError, ValidationError
from apps.platform.models import RestoreTombstone
from apps.platform.services.audit import record_audit_event
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

RECOVERY_TTL = timedelta(hours=24)
Status = MfaRecoveryRequest.Status


def _audit(actor: AppUser, action: str, recovery: MfaRecoveryRequest, role: str, policy_id: str) -> None:
    record_audit_event(
        action=action,
        resource_type="mfa_recovery",
        resource_id=str(recovery.pk),
        outcome="success",
        actor_id=actor.pk,
        actor_role=role,
        policy_id=policy_id,
        metadata={"user_id": str(recovery.user_id), "status": recovery.status},
    )


def request_mfa_recovery(
    actor: AppUser, user_id: uuid.UUID, reason: str, *, now: datetime | None = None
) -> MfaRecoveryRequest:
    now = now or timezone.now()
    if not reason.strip():
        raise ValidationError("A reason is required.")
    decision = authorize(actor, Action.MFA_RECOVERY_REQUEST, AuthorizationContext(now=now))
    with rls_transaction(SYSTEM_CONTEXT):
        user = AppUser.objects.filter(pk=user_id).first()
    if user is None:
        raise NotFoundError("User not found.")
    _authorize_target(actor, user, now, frozenset({str(user.pk)}))
    with rls_transaction(SYSTEM_CONTEXT):
        MfaRecoveryRequest.objects.filter(user=user, status=Status.PENDING, expires_at__lte=now).update(
            status=Status.EXPIRED, decided_at=now
        )
        try:
            with transaction.atomic():
                recovery = MfaRecoveryRequest.objects.create(
                    user=user,
                    requested_by=actor,
                    reason=reason.strip(),
                    created_at=now,
                    expires_at=now + RECOVERY_TTL,
                )
        except IntegrityError:
            raise ConflictError("This account already has a pending MFA recovery.") from None
        _audit(actor, "mfa_recovery.request", recovery, acting_role(decision), decision.policy_id)
        enqueue_outbox_event("identity.mfa_recovery_requested", {"request_id": str(recovery.pk)})
    return recovery


def _authorize_target(actor: AppUser, user: AppUser, now: datetime, disallowed: frozenset[str]) -> None:
    """Resetting a privileged account's MFA is privileged access management: only a System Admin may."""
    if has_privileged_role(user, now):
        authorize(actor, Action.ACCESS_GRANT_PRIVILEGED, AuthorizationContext(now=now, disallow_actor_ids=disallowed))


def _decide(
    actor: AppUser, request_id: uuid.UUID, now: datetime, *, disallow_requester: bool
) -> tuple[MfaRecoveryRequest, str, str]:
    with rls_transaction(SYSTEM_CONTEXT):
        recovery = MfaRecoveryRequest.objects.select_related("user").filter(pk=request_id).first()
    if recovery is None:
        raise NotFoundError("Recovery request not found.")
    disallowed = frozenset({str(recovery.user_id)} | ({str(recovery.requested_by_id)} if disallow_requester else set()))
    decision = authorize(
        actor,
        Action.MFA_RECOVERY_DECIDE,
        AuthorizationContext(now=now, disallow_actor_ids=disallowed),
    )
    _authorize_target(actor, recovery.user, now, disallowed)
    return recovery, acting_role(decision), decision.policy_id


def _locked(request_id: uuid.UUID, now: datetime, *, expected: str) -> MfaRecoveryRequest:
    recovery = MfaRecoveryRequest.objects.select_for_update().get(pk=request_id)
    status = recovery.status_at(now)
    if status != expected:
        raise ConflictError(f"This recovery request is {status}.")
    return recovery


def approve_mfa_recovery(actor: AppUser, request_id: uuid.UUID, *, now: datetime | None = None) -> MfaRecoveryRequest:
    now = now or timezone.now()
    _, role, policy_id = _decide(actor, request_id, now, disallow_requester=True)
    with rls_transaction(SYSTEM_CONTEXT):
        recovery = _locked(request_id, now, expected=Status.PENDING)
        recovery.status = Status.APPROVED
        recovery.approved_by = actor
        recovery.decided_at = now
        recovery.save(update_fields=["status", "approved_by", "decided_at"])
        _audit(actor, "mfa_recovery.approve", recovery, role, policy_id)
    return recovery


def reject_mfa_recovery(actor: AppUser, request_id: uuid.UUID, *, now: datetime | None = None) -> MfaRecoveryRequest:
    now = now or timezone.now()
    _, role, policy_id = _decide(actor, request_id, now, disallow_requester=False)
    with rls_transaction(SYSTEM_CONTEXT):
        recovery = _locked(request_id, now, expected=Status.PENDING)
        recovery.status = Status.REJECTED
        recovery.decided_at = now
        recovery.save(update_fields=["status", "decided_at"])
        _audit(actor, "mfa_recovery.reject", recovery, role, policy_id)
    return recovery


def complete_mfa_recovery(actor: AppUser, request_id: uuid.UUID, *, now: datetime | None = None) -> MfaRecoveryRequest:
    """Remove the account's authenticators so it must enrol again, end every session it has, and
    retire its password: whoever holds the old password must not be the one who enrols next. The
    holder sets a new password through the emailed reset link, which proves control of the mailbox."""
    now = now or timezone.now()
    _, role, policy_id = _decide(actor, request_id, now, disallow_requester=False)
    with rls_transaction(SYSTEM_CONTEXT):
        recovery = _locked(request_id, now, expected=Status.APPROVED)
        user = AppUser.objects.select_for_update().get(pk=recovery.user_id)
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
        record_audit_event(
            action="mfa_recovery.complete",
            resource_type="mfa_recovery",
            resource_id=str(recovery.pk),
            outcome="success",
            actor_id=actor.pk,
            actor_role=role,
            policy_id=policy_id,
            metadata={"user_id": str(user.pk), "authenticators_removed": removed, "sessions_revoked": revoked},
        )
        enqueue_outbox_event(
            "identity.mfa_recovery_completed", {"request_id": str(recovery.pk), "user_id": str(user.pk)}
        )
        enqueue_outbox_event("identity.password_reset_required", {"user_id": str(user.pk), "email": user.email})
    return recovery


def approve_and_complete_mfa_recovery(
    actor: AppUser, request_id: uuid.UUID, *, now: datetime | None = None
) -> MfaRecoveryRequest:
    """The second administrator's approval resets the account at once, in one transaction."""
    now = now or timezone.now()
    with transaction.atomic():
        with rls_transaction(SYSTEM_CONTEXT):
            # Lock the account before approval records its audit event: the audit chain lock must be
            # the last lock taken, or this would deadlock with the account's own in-flight request.
            target = MfaRecoveryRequest.objects.filter(pk=request_id).values_list("user_id", flat=True).first()
            if target is not None:
                AppUser.objects.select_for_update().filter(pk=target).first()
        approve_mfa_recovery(actor, request_id, now=now)
        return complete_mfa_recovery(actor, request_id, now=now)


def list_mfa_recoveries(actor: AppUser, page: Page, *, now: datetime | None = None) -> list[MfaRecoveryRequest]:
    authorize(actor, Action.MFA_RECOVERY_REQUEST, AuthorizationContext(now=now or timezone.now()))
    with rls_transaction(SYSTEM_CONTEXT):
        return list(page.apply(MfaRecoveryRequest.objects.order_by("-created_at", "-id")))

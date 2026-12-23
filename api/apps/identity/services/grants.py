"""Role grants and account disabling. Every change is authorized, audited and, where it removes access,
recorded as a restore tombstone and followed by an authorization-revision bump that ends sessions."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.identity.domain.policy import Action, AuthorizationContext
from apps.identity.domain.roles import (
    ORGANIZATION_SCOPE_FORBIDDEN_ROLES,
    PRIVILEGED_ROLES,
    Role,
    ScopeType,
    clearance_to_assign,
)
from apps.identity.domain.roles import SensitivityTier as Tier
from apps.identity.models import AppUser, RoleGrant
from apps.identity.services.authorization import (
    acting_role,
    authorize,
    check_parent_event,
    has_privileged_role,
    scope_ref,
)
from apps.identity.services.paging import Page
from apps.identity.services.restore import record_tombstone
from apps.identity.services.sessions import revoke_all_sessions
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.models import RestoreTombstone
from apps.platform.services.audit import record_audit_event
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction


@dataclass(frozen=True, slots=True)
class GrantRequest:
    user_id: uuid.UUID
    role: Role
    scope_type: ScopeType
    reason: str
    scope_id: uuid.UUID | None = None
    scope_ref: str = ""
    include_descendants: bool = False
    parent_event_id: uuid.UUID | None = None
    parent_event_ref: str = ""
    sensitivity_tier: Tier = Tier.STANDARD
    has_safeguarding_grant: bool = False
    valid_until: datetime | None = None


def _active_user(user_id: uuid.UUID) -> AppUser:
    user = AppUser.objects.select_for_update().filter(pk=user_id).first()
    if user is None:
        raise NotFoundError("User not found.")
    if user.access_refusal() is not None:
        raise ConflictError("This account is disabled.")
    return user


_ADMIN_ROSTER_LOCK = 7_150_301_002


def _lock_admin_roster() -> None:
    """Serialize changes that can remove a System Admin, so two admins removing each other cannot
    both pass the last-admin check. Held to the end of the transaction; taken only on those rare paths."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_ADMIN_ROSTER_LOCK])


def _system_admin_holders(now: datetime, *, excluding_grant: uuid.UUID | None = None) -> set[uuid.UUID]:
    """Usable accounts holding a live, permanent organization-wide System Admin grant. A grant that
    will expire does not count: it would leave the organization without an administrator later."""
    live = RoleGrant.objects.filter(
        role=Role.SYSTEM_ADMIN.value,
        scope_type=ScopeType.ORGANIZATION.value,
        revoked_at__isnull=True,
        valid_from__lte=now,
        valid_until__isnull=True,
        user__is_active=True,
        user__deactivated_at__isnull=True,
        user__recovery_pending=False,
    )
    if excluding_grant is not None:
        live = live.exclude(pk=excluding_grant)
    return set(live.values_list("user_id", flat=True))


def _close_expired(target: AppUser, request: GrantRequest, now: datetime) -> None:
    """An expired grant for the same role and scope is closed, so the role can be given again."""
    RoleGrant.objects.filter(
        user=target,
        role=request.role.value,
        scope_type=request.scope_type.value,
        scope_id=request.scope_id,
        scope_ref=request.scope_ref,
        revoked_at__isnull=True,
        valid_until__lte=now,
    ).update(revoked_at=now, revocation_reason="Expired.")


def grant_role(actor: AppUser, request: GrantRequest, *, now: datetime | None = None) -> RoleGrant:
    now = now or timezone.now()
    if request.user_id == actor.pk:
        raise PermissionDeniedError(
            "You cannot approve a role for yourself.", details={"policy_id": "pol.no-self-grant"}
        )
    if request.scope_type == ScopeType.ORGANIZATION and request.role in ORGANIZATION_SCOPE_FORBIDDEN_ROLES:
        raise ValidationError(f"The {request.role.value} role cannot have organization-wide scope.")
    if request.include_descendants and request.scope_type != ScopeType.EVENT:
        raise ValidationError("Only an event grant can include its child activities.")
    if request.valid_until is not None and request.valid_until <= now:
        raise ValidationError("valid_until must be in the future.")
    if not request.reason.strip():
        raise ValidationError("A reason is required.")

    target_scope = scope_ref(request.scope_type, request.scope_id, request.scope_ref)
    check_parent_event(request.scope_type, request.parent_event_id, request.parent_event_ref)
    tier = clearance_to_assign(request.role, request.sensitivity_tier, request.has_safeguarding_grant)
    decision = authorize(
        actor,
        Action.ACCESS_GRANT,
        AuthorizationContext(
            now=now,
            required_scope=target_scope,
            sensitivity=tier,
            delegates_descendants=request.include_descendants,
        ),
    )
    if request.role in PRIVILEGED_ROLES:
        authorize(actor, Action.ACCESS_GRANT_PRIVILEGED, AuthorizationContext(now=now))

    with rls_transaction(SYSTEM_CONTEXT):
        target = _active_user(request.user_id)
        was_privileged = has_privileged_role(target, now)
        _close_expired(target, request, now)
        try:
            with transaction.atomic():
                grant = RoleGrant.objects.create(
                    user=target,
                    role=request.role.value,
                    scope_type=request.scope_type.value,
                    scope_id=request.scope_id,
                    scope_ref=request.scope_ref,
                    include_descendants=request.include_descendants,
                    parent_event_id=request.parent_event_id,
                    parent_event_ref=request.parent_event_ref.strip(),
                    sensitivity_tier=request.sensitivity_tier.value,
                    has_safeguarding_grant=request.has_safeguarding_grant,
                    valid_from=now,
                    valid_until=request.valid_until,
                    approved_by=actor,
                    approval_reason=request.reason.strip(),
                    created_at=now,
                )
        except IntegrityError:
            raise ConflictError("This person already holds that role in that scope.") from None
        if not was_privileged and has_privileged_role(target, now):
            target.bump_authorization_revision()
        record_audit_event(
            action="grant.assign",
            resource_type="role_grant",
            resource_id=str(grant.pk),
            outcome="success",
            actor_id=actor.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={"user_id": str(target.pk), "role": grant.role, "scope_type": grant.scope_type},
        )
        enqueue_outbox_event("identity.grant_assigned", {"grant_id": str(grant.pk), "user_id": str(target.pk)})
    return grant


def revoke_role_grant(actor: AppUser, grant_id: uuid.UUID, reason: str, *, now: datetime | None = None) -> RoleGrant:
    now = now or timezone.now()
    if not reason.strip():
        raise ValidationError("A reason is required.")
    with rls_transaction(SYSTEM_CONTEXT):
        grant = RoleGrant.objects.select_related("user").filter(pk=grant_id).first()
    if grant is None:
        raise NotFoundError("Grant not found.")
    decision = authorize(
        actor,
        Action.ACCESS_REVOKE,
        AuthorizationContext(
            now=now,
            required_scope=scope_ref(grant.scope_type, grant.scope_id, grant.scope_ref),
            sensitivity=clearance_to_assign(
                Role(grant.role), Tier(grant.sensitivity_tier), grant.has_safeguarding_grant
            ),
        ),
    )
    if Role(grant.role) in PRIVILEGED_ROLES:
        authorize(actor, Action.ACCESS_GRANT_PRIVILEGED, AuthorizationContext(now=now))

    with rls_transaction(SYSTEM_CONTEXT):
        if grant.role == Role.SYSTEM_ADMIN.value:
            _lock_admin_roster()
        grant = RoleGrant.objects.select_for_update().select_related("user").get(pk=grant_id)
        if grant.revoked_at is not None:
            raise ConflictError("This grant is already revoked.")
        if grant.role == Role.SYSTEM_ADMIN.value and not _system_admin_holders(now, excluding_grant=grant.pk):
            raise ConflictError("This is the last active System Admin grant; assign another first.")
        grant.revoked_at = now
        grant.revoked_by = actor
        grant.revocation_reason = reason.strip()
        grant.save(update_fields=["revoked_at", "revoked_by", "revocation_reason"])
        grant.user.bump_authorization_revision()
        record_tombstone(RestoreTombstone.ControlType.GRANT_REVOKED, grant.pk, reason, now=now)
        record_audit_event(
            action="grant.revoke",
            resource_type="role_grant",
            resource_id=str(grant.pk),
            outcome="success",
            actor_id=actor.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={"user_id": str(grant.user_id), "role": grant.role},
        )
        enqueue_outbox_event("identity.grant_revoked", {"grant_id": str(grant.pk), "user_id": str(grant.user_id)})
    return grant


def disable_user(actor: AppUser, user_id: uuid.UUID, reason: str, *, now: datetime | None = None) -> AppUser:
    now = now or timezone.now()
    if user_id == actor.pk:
        raise PermissionDeniedError(
            "You cannot disable your own account.", details={"policy_id": "pol.no-self-disable"}
        )
    if not reason.strip():
        raise ValidationError("A reason is required.")
    decision = authorize(actor, Action.USER_DISABLE, AuthorizationContext(now=now))
    with rls_transaction(SYSTEM_CONTEXT):
        target = AppUser.objects.filter(pk=user_id).first()
    if target is not None and has_privileged_role(target, now):
        authorize(actor, Action.ACCESS_GRANT_PRIVILEGED, AuthorizationContext(now=now))
    with rls_transaction(SYSTEM_CONTEXT):
        _lock_admin_roster()
        user = AppUser.objects.select_for_update().filter(pk=user_id).first()
        if user is None:
            raise NotFoundError("User not found.")
        if not user.is_active:
            raise ConflictError("This account is already disabled.")
        holders = _system_admin_holders(now)
        if user.pk in holders and not holders - {user.pk}:
            raise ConflictError("This is the last active System Admin; assign another first.")
        user.is_active = False
        user.deactivated_at = now
        user.save(update_fields=["is_active", "deactivated_at", "updated_at"])
        user.bump_authorization_revision()
        revoked = revoke_all_sessions(user, "user_disabled", now=now)
        record_tombstone(RestoreTombstone.ControlType.USER_DEACTIVATED, user.pk, reason, now=now)
        record_audit_event(
            action="user.disable",
            resource_type="user",
            resource_id=str(user.pk),
            outcome="success",
            actor_id=actor.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={"sessions_revoked": revoked},
        )
        enqueue_outbox_event("identity.user_disabled", {"user_id": str(user.pk)})
    return user


def list_grants(
    actor: AppUser, page: Page, *, user_id: uuid.UUID | None = None, now: datetime | None = None
) -> list[RoleGrant]:
    authorize(actor, Action.ACCESS_VIEW, AuthorizationContext(now=now or timezone.now()))
    with rls_transaction(SYSTEM_CONTEXT):
        grants = RoleGrant.objects.order_by("-created_at", "-id")
        if user_id is not None:
            grants = grants.filter(user_id=user_id)
        return list(page.apply(grants))

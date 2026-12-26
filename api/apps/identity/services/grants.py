"""Role grants and account disabling. Every change is authorized, audited and, where it removes access,
recorded as a restore tombstone and followed by an authorization-revision bump that ends sessions."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.identity.domain.policy import Action, AuthorizationContext, PolicyDecision, scope_label_key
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
    has_privileged_role,
    require_current,
)
from apps.identity.services.compartments import in_own_compartment
from apps.identity.services.locking import lock_accounts, lock_admin_roster, lock_scope_name
from apps.identity.services.mfa import require_passkey
from apps.identity.services.restore import record_tombstone
from apps.identity.services.scopes import ResolvedScope, resolve_scope
from apps.identity.services.sessions import revoke_all_sessions
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.models import RestoreTombstone
from apps.platform.services.audit import record_audit_event
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.paging import OffsetPage, Page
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
    sensitivity_tier: Tier = Tier.STANDARD
    has_safeguarding_grant: bool = False
    valid_until: datetime | None = None


def _usable_target(accounts: dict[uuid.UUID, AppUser], user_id: uuid.UUID) -> AppUser:
    user = accounts.get(user_id)
    if user is None:
        raise NotFoundError("User not found.")
    if user.access_refusal() is not None:
        raise ConflictError("This account is disabled.")
    return user


ALREADY_HELD = "This person already holds that role in that scope."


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


def _make_way(target: AppUser, request: GrantRequest, resolved: ResolvedScope, now: datetime) -> None:
    """An expired grant for the same role and scope is closed, so the role can be given again. One in force
    is a conflict, also when it was scheduled ahead and the database would allow another beside it."""
    same = RoleGrant.objects.filter(
        user=target,
        role=request.role.value,
        scope_type=request.scope_type.value,
        scope_id=resolved.target.scope_id,
        scope_key=scope_label_key(request.scope_type, resolved.target.scope_id, resolved.scope_ref),
        revoked_at__isnull=True,
    )
    same.filter(valid_until__lte=now).update(revoked_at=now, revocation_reason="Expired.")
    if same.filter(valid_from__lte=now).exists():
        raise ConflictError(ALREADY_HELD)


def _validate(actor: AppUser, request: GrantRequest, now: datetime) -> None:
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


def _authorize_assignment(
    actor: AppUser, request: GrantRequest, resolved: ResolvedScope, now: datetime
) -> PolicyDecision:
    decision = authorize(
        actor,
        Action.ACCESS_GRANT,
        AuthorizationContext(
            now=now,
            required_scope=resolved.target,
            scope_ancestors=resolved.ancestors,
            sensitivity=clearance_to_assign(request.role, request.sensitivity_tier, request.has_safeguarding_grant),
            delegates_descendants=request.include_descendants,
        ),
    )
    if request.role in PRIVILEGED_ROLES:
        authorize(actor, Action.ACCESS_GRANT_PRIVILEGED, AuthorizationContext(now=now))
    return decision


@in_own_compartment
def grant_role(actor: AppUser, request: GrantRequest, *, now: datetime | None = None) -> RoleGrant:
    now = now or timezone.now()
    _validate(actor, request, now)
    with rls_transaction(SYSTEM_CONTEXT):
        if request.scope_id is None:
            lock_scope_name(request.scope_type, request.scope_ref)
        accounts = lock_accounts(actor.pk, request.user_id)
        approver = require_current(actor, accounts.get(actor.pk))
        resolved = resolve_scope(request.scope_type, request.scope_id, request.scope_ref, hold=True)
        decision = _authorize_assignment(approver, request, resolved, now)
        target = _usable_target(accounts, request.user_id)
        was_privileged = has_privileged_role(target, now)
        _make_way(target, request, resolved, now)
        try:
            with transaction.atomic():
                grant = RoleGrant.objects.create(
                    user=target,
                    role=request.role.value,
                    scope_type=request.scope_type.value,
                    scope_id=resolved.target.scope_id,
                    scope_ref=resolved.scope_ref,
                    include_descendants=request.include_descendants,
                    sensitivity_tier=request.sensitivity_tier.value,
                    has_safeguarding_grant=request.has_safeguarding_grant,
                    valid_from=now,
                    valid_until=request.valid_until,
                    approved_by=approver,
                    approval_reason=request.reason.strip(),
                    created_at=now,
                )
        except IntegrityError:
            raise ConflictError(ALREADY_HELD) from None
        if request.role in PRIVILEGED_ROLES:
            require_passkey(target, now)
        if not was_privileged and has_privileged_role(target, now):
            target.bump_authorization_revision()
        enqueue_outbox_event("identity.grant_assigned", {"grant_id": str(grant.pk), "user_id": str(target.pk)})
        record_audit_event(
            action="grant.assign",
            resource_type="role_grant",
            resource_id=str(grant.pk),
            outcome="success",
            actor_id=approver.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={"user_id": str(target.pk), "role": grant.role, "scope_type": grant.scope_type},
        )
    return grant


def _authorize_revocation(actor: AppUser, grant: RoleGrant, now: datetime) -> PolicyDecision:
    held = resolve_scope(ScopeType(grant.scope_type), grant.scope_id, grant.scope_ref, stored=True)
    decision = authorize(
        actor,
        Action.ACCESS_REVOKE,
        AuthorizationContext(
            now=now,
            required_scope=held.target,
            scope_ancestors=held.ancestors,
            sensitivity=clearance_to_assign(
                Role(grant.role), Tier(grant.sensitivity_tier), grant.has_safeguarding_grant
            ),
            delegates_descendants=grant.include_descendants,
        ),
    )
    if Role(grant.role) in PRIVILEGED_ROLES:
        authorize(actor, Action.ACCESS_GRANT_PRIVILEGED, AuthorizationContext(now=now))
    return decision


@in_own_compartment
def revoke_role_grant(actor: AppUser, grant_id: uuid.UUID, reason: str, *, now: datetime | None = None) -> RoleGrant:
    now = now or timezone.now()
    if not reason.strip():
        raise ValidationError("A reason is required.")
    with rls_transaction(SYSTEM_CONTEXT):
        # A grant's role and holder never change, so they are safe to read before the locks they decide.
        found = RoleGrant.objects.filter(pk=grant_id).values_list("user_id", "role").first()
        if found is None:
            raise NotFoundError("Grant not found.")
        holder_id, role = found
        if role == Role.SYSTEM_ADMIN.value:
            lock_admin_roster()
        accounts = lock_accounts(actor.pk, holder_id)
        revoker = require_current(actor, accounts.get(actor.pk))
        grant = RoleGrant.objects.select_for_update().get(pk=grant_id)
        decision = _authorize_revocation(revoker, grant, now)
        if grant.revoked_at is not None:
            raise ConflictError("This grant is already revoked.")
        if role == Role.SYSTEM_ADMIN.value and not _system_admin_holders(now, excluding_grant=grant.pk):
            raise ConflictError("This is the last active System Admin grant; assign another first.")
        grant.close(reason.strip(), now, by=revoker)
        accounts[holder_id].bump_authorization_revision()
        # The reason stays on the grant only, where an erasure of its holder finds it.
        record_tombstone(RestoreTombstone.ControlType.GRANT_REVOKED, grant.pk, "", now=now)
        enqueue_outbox_event("identity.grant_revoked", {"grant_id": str(grant.pk), "user_id": str(holder_id)})
        record_audit_event(
            action="grant.revoke",
            resource_type="role_grant",
            resource_id=str(grant.pk),
            outcome="success",
            actor_id=revoker.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={"user_id": str(holder_id), "role": grant.role},
        )
    return grant


@in_own_compartment
def disable_user(actor: AppUser, user_id: uuid.UUID, reason: str, *, now: datetime | None = None) -> AppUser:
    now = now or timezone.now()
    if user_id == actor.pk:
        raise PermissionDeniedError(
            "You cannot disable your own account.", details={"policy_id": "pol.no-self-disable"}
        )
    if not reason.strip():
        raise ValidationError("A reason is required.")
    with rls_transaction(SYSTEM_CONTEXT):
        lock_admin_roster()
        accounts = lock_accounts(actor.pk, user_id)
        admin = require_current(actor, accounts.get(actor.pk))
        decision = authorize(admin, Action.USER_DISABLE, AuthorizationContext(now=now))
        user = accounts.get(user_id)
        if user is None:
            raise NotFoundError("User not found.")
        if has_privileged_role(user, now):
            authorize(admin, Action.ACCESS_GRANT_PRIVILEGED, AuthorizationContext(now=now))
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
        enqueue_outbox_event("identity.user_disabled", {"user_id": str(user.pk)})
        record_audit_event(
            action="user.disable",
            resource_type="user",
            resource_id=str(user.pk),
            outcome="success",
            actor_id=admin.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={"sessions_revoked": revoked},
        )
    return user


@in_own_compartment
def list_grants(
    actor: AppUser, page: Page, *, user_id: uuid.UUID | None = None, now: datetime | None = None
) -> OffsetPage[RoleGrant]:
    authorize(actor, Action.ACCESS_VIEW, AuthorizationContext(now=now or timezone.now()))
    with rls_transaction(SYSTEM_CONTEXT):
        grants = RoleGrant.objects.order_by("-created_at", "-id")
        if user_id is not None:
            grants = grants.filter(user_id=user_id)
        return page.of(grants)

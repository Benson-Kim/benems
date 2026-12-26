"""Invitations: the only way an account is created.

The token is 256 random bits shown to nobody but the invitee. The database keeps only its SHA-256
digest; the outbox message carries the token sealed for the mail worker.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import quote

from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as FieldValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.identity.domain.policy import Action, AuthorizationContext, PolicyDecision
from apps.identity.domain.roles import (
    ORGANIZATION_SCOPE_FORBIDDEN_ROLES,
    PRIVILEGED_ROLES,
    Role,
    ScopeType,
    clearance_to_assign,
)
from apps.identity.domain.roles import SensitivityTier as Tier
from apps.identity.models import AppUser, Invitation, RoleGrant, normalize_email_address
from apps.identity.services.authorization import (
    PolicyCheck,
    acting_role,
    authorize,
    authorize_whole_actor,
    require_current,
)
from apps.identity.services.compartments import in_own_compartment
from apps.identity.services.locking import lock_accounts, lock_scope_name
from apps.identity.services.restore import record_tombstone
from apps.identity.services.scopes import ResolvedScope, hold_scope, resolve_scope
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.models import RestoreTombstone
from apps.platform.services.audit import record_audit_event
from apps.platform.services.crypto import KeyRing, seal
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.paging import OffsetPage, Page
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

DEFAULT_INVITATION_TTL = timedelta(hours=48)
MAX_INVITATION_TTL = timedelta(days=14)
# One message for every unusable token, so the response never says whether a token exists.
INVALID_INVITATION = "This invitation is invalid or has expired."


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def invitation_link(public_origin: str, token: str) -> str:
    """The absolute link the mail worker sends to the invitee, from the web app's configured public origin
    (never a request's Host header) and the unsealed token."""
    return public_origin.rstrip("/") + str(settings.INVITATION_FRONTEND_URL).format(token=quote(token, safe=""))


@dataclass(frozen=True, slots=True)
class InvitationRequest:
    email: str
    intended_role: Role
    scope_type: ScopeType
    reason: str
    scope_id: uuid.UUID | None = None
    scope_ref: str = ""
    include_descendants: bool = False
    sensitivity_tier: Tier = Tier.STANDARD
    ttl: timedelta = DEFAULT_INVITATION_TTL


@dataclass(frozen=True, slots=True)
class IssuedInvitation:
    invitation: Invitation
    token: str


def _authorize_holder(
    check: PolicyCheck,
    action: Action,
    account: AppUser,
    *,
    role: Role,
    scope: ResolvedScope,
    tier: Tier,
    include_descendants: bool,
    now: datetime,
) -> PolicyDecision:
    """Whether ``account`` may offer this access, or withdraw the offer. An offer is checked when it is
    issued and again when it is redeemed, so an invitation never outlives its issuer's authority."""
    decision = check(
        account,
        action,
        AuthorizationContext(
            now=now,
            required_scope=scope.target,
            scope_ancestors=scope.ancestors,
            sensitivity=clearance_to_assign(role, tier, False),
            delegates_descendants=include_descendants,
        ),
    )
    if role in PRIVILEGED_ROLES:
        check(account, Action.ACCESS_GRANT_PRIVILEGED, AuthorizationContext(now=now))
    return decision


def _authorize_for(
    check: PolicyCheck, action: Action, account: AppUser, invitation: Invitation, now: datetime
) -> PolicyDecision:
    return _authorize_holder(
        check,
        action,
        account,
        role=Role(invitation.intended_role),
        scope=resolve_scope(ScopeType(invitation.scope_type), invitation.scope_id, invitation.scope_ref, stored=True),
        tier=Tier(invitation.sensitivity_tier),
        include_descendants=invitation.include_descendants,
        now=now,
    )


def _still_authorized(inviter: AppUser | None, invitation: Invitation, now: datetime) -> bool:
    if inviter is None or inviter.access_refusal() is not None:
        return False
    try:
        _authorize_for(authorize_whole_actor, Action.ACCESS_INVITE, inviter, invitation, now)
    except (PermissionDeniedError, ValidationError):
        return False
    return True


@in_own_compartment
def issue_invitation(actor: AppUser, request: InvitationRequest, *, now: datetime | None = None) -> IssuedInvitation:
    now = now or timezone.now()
    email = normalize_email_address(request.email)
    if not email or "@" not in email:
        raise ValidationError("A valid email address is required.")
    if request.scope_type == ScopeType.ORGANIZATION and request.intended_role in ORGANIZATION_SCOPE_FORBIDDEN_ROLES:
        raise ValidationError(f"The {request.intended_role.value} role cannot have organization-wide scope.")
    if request.include_descendants and request.scope_type != ScopeType.EVENT:
        raise ValidationError("Only an event invitation can include its child activities.")
    if not timedelta(minutes=5) <= request.ttl <= MAX_INVITATION_TTL:
        raise ValidationError("An invitation must expire between 5 minutes and 14 days after it is issued.")
    if not request.reason.strip():
        raise ValidationError("A reason is required.")

    token = secrets.token_urlsafe(32)
    with rls_transaction(SYSTEM_CONTEXT):
        if request.scope_id is None:
            lock_scope_name(request.scope_type, request.scope_ref)
        inviter = require_current(actor, lock_accounts(actor.pk).get(actor.pk))
        resolved = resolve_scope(request.scope_type, request.scope_id, request.scope_ref, hold=True)
        decision = _authorize_holder(
            authorize,
            Action.ACCESS_INVITE,
            inviter,
            role=request.intended_role,
            scope=resolved,
            tier=request.sensitivity_tier,
            include_descendants=request.include_descendants,
            now=now,
        )
        if AppUser.objects.filter(email=email).exists():
            raise ConflictError("An account with this email already exists; assign a role instead.")
        invitation = Invitation.objects.create(
            email=email,
            token_digest=token_digest(token),
            intended_role=request.intended_role.value,
            scope_type=request.scope_type.value,
            scope_id=resolved.target.scope_id,
            scope_ref=resolved.scope_ref,
            include_descendants=request.include_descendants,
            sensitivity_tier=request.sensitivity_tier.value,
            invited_by=inviter,
            approved_by=inviter,
            approval_reason=request.reason.strip(),
            created_at=now,
            expires_at=now + request.ttl,
        )
        enqueue_outbox_event(
            "identity.invitation_issued",
            {"invitation_id": str(invitation.pk), "email": email, "sealed_token": seal(token, KeyRing.OUTBOX)},
        )
        record_audit_event(
            action="invitation.issue",
            resource_type="invitation",
            resource_id=str(invitation.pk),
            outcome="success",
            actor_id=actor.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={"role": invitation.intended_role, "scope_type": invitation.scope_type},
        )
    return IssuedInvitation(invitation=invitation, token=token)


def accept_invitation(token: str, password: str, *, display_name: str = "", now: datetime | None = None) -> AppUser:
    """Redeem an invitation once: concurrent redemptions of one token produce exactly one account."""
    now = now or timezone.now()
    if not token or len(token) > 128:
        raise ValidationError(INVALID_INVITATION)
    with rls_transaction(SYSTEM_CONTEXT):
        by_token = Invitation.objects.filter(token_digest=token_digest(token))
        offered = by_token.first()
        if offered is not None and offered.scope_id is None:
            lock_scope_name(offered.scope_type, offered.scope_ref)
            offered = by_token.first()
        inviter_id = offered.approved_by_id if offered is not None else None
        inviter = lock_accounts(inviter_id).get(inviter_id) if inviter_id is not None else None
        hold_scope(offered.scope_id if offered is not None else None)
        invitation = by_token.select_for_update().first()
        if (
            invitation is None
            or invitation.consumed_at is not None
            or invitation.revoked_at is not None
            or invitation.expires_at <= now
            or not _still_authorized(inviter, invitation, now)
        ):
            raise ValidationError(INVALID_INVITATION)
        if AppUser.objects.filter(email=invitation.email).exists():
            raise ValidationError(INVALID_INVITATION)
        candidate = AppUser(email=invitation.email, display_name=display_name.strip()[:150])
        try:
            validate_password(password, user=candidate)
        except FieldValidationError as exc:
            raise ValidationError("Choose a stronger password.", details={"password": list(exc.messages)}) from None
        try:
            with transaction.atomic():
                user = AppUser.objects.create_user(
                    invitation.email,
                    password,
                    display_name=display_name.strip()[:150],
                    must_enroll_mfa=True,
                    requires_passkey=invitation.intended_role in PRIVILEGED_ROLES,
                    created_at=now,
                )
        except IntegrityError:
            raise ValidationError(INVALID_INVITATION) from None
        # The token arrived by email, which proves the address.
        EmailAddress.objects.create(user=user, email=user.email, verified=True, primary=True)
        grant = RoleGrant.objects.create(
            user=user,
            role=invitation.intended_role,
            scope_type=invitation.scope_type,
            scope_id=invitation.scope_id,
            scope_ref=invitation.scope_ref,
            include_descendants=invitation.include_descendants,
            sensitivity_tier=invitation.sensitivity_tier,
            valid_from=now,
            approved_by=inviter,
            approval_reason=invitation.approval_reason,
            created_at=now,
        )
        invitation.consumed_at = now
        invitation.consumed_user = user
        invitation.save(update_fields=["consumed_at", "consumed_user"])
        enqueue_outbox_event(
            "identity.invitation_accepted", {"invitation_id": str(invitation.pk), "user_id": str(user.pk)}
        )
        record_audit_event(
            action="invitation.accept",
            resource_type="invitation",
            resource_id=str(invitation.pk),
            outcome="success",
            actor_id=user.pk,
            metadata={"grant_id": str(grant.pk), "role": grant.role},
        )
    return user


@in_own_compartment
def revoke_invitation(actor: AppUser, invitation_id: uuid.UUID, *, now: datetime | None = None) -> Invitation:
    now = now or timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        revoker = require_current(actor, lock_accounts(actor.pk).get(actor.pk))
        invitation = Invitation.objects.select_for_update().filter(pk=invitation_id).first()
        if invitation is None:
            raise NotFoundError("Invitation not found.")
        decision = _authorize_for(authorize, Action.ACCESS_REVOKE, revoker, invitation, now)
        if invitation.consumed_at is not None:
            raise ConflictError("This invitation was already accepted; revoke the role grant instead.")
        if invitation.revoked_at is not None:
            raise ConflictError("This invitation is already revoked.")
        invitation.revoked_at = now
        invitation.save(update_fields=["revoked_at"])
        record_tombstone(RestoreTombstone.ControlType.INVITATION_REVOKED, invitation.pk, "Invitation revoked", now=now)
        record_audit_event(
            action="invitation.revoke",
            resource_type="invitation",
            resource_id=str(invitation.pk),
            outcome="success",
            actor_id=revoker.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
        )
    return invitation


@in_own_compartment
def list_invitations(actor: AppUser, page: Page, *, now: datetime | None = None) -> OffsetPage[Invitation]:
    authorize(actor, Action.ACCESS_VIEW, AuthorizationContext(now=now or timezone.now()))
    with rls_transaction(SYSTEM_CONTEXT):
        return page.of(Invitation.objects.order_by("-created_at", "-id"))

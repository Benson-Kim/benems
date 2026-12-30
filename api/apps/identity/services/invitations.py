"""Invitations: the only way an account is created.

The token is 256 random bits shown to nobody but the invitee. The database keeps only its SHA-256
digest; the outbox message carries the token sealed for the mail worker.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import quote

from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as FieldValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.identity.domain.policy import Action, AuthorizationContext, PolicyDecision
from apps.identity.domain.roles import (
    EXTENDABLE_SCOPES,
    MAX_TIME_BOXED_DAYS,
    PRIVILEGED_ROLES,
    SAFEGUARDING_CLEARED_ROLES,
    TIME_BOXED_ROLES,
    Role,
    ScopeType,
    clearance_to_assign,
    why_not_in_scope,
)
from apps.identity.domain.roles import SensitivityTier as Tier
from apps.identity.models import AppUser, Invitation, RoleGrant, normalize_email_address
from apps.identity.services.authorization import (
    PolicyCheck,
    acting_role,
    authorize,
    authorize_whole_actor,
    load_actor,
    load_whole_actor,
    require_current,
)
from apps.identity.services.compartments import in_own_compartment
from apps.identity.services.directory import sync_directory_visibility
from apps.identity.services.grants import giver_authority_ends, refuse_outlasting
from apps.identity.services.locking import lock_accounts, lock_scope_name
from apps.identity.services.place_rules import names_no_hidden_place, refuse_closed_role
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
    grant_valid_days: int | None = None


@dataclass(frozen=True, slots=True)
class IssuedInvitation:
    invitation: Invitation
    token: str
    decision: PolicyDecision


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
    # Two custodians must agree on a person, which cannot happen before that person has an account.
    if Role(invitation.intended_role) in SAFEGUARDING_CLEARED_ROLES:
        return False
    try:
        _authorize_for(authorize_whole_actor, Action.ACCESS_INVITE, inviter, invitation, now)
    except (PermissionDeniedError, ValidationError):
        return False
    return True


def _days_of_access(request: InvitationRequest) -> int | None:
    days = request.grant_valid_days
    if request.intended_role in TIME_BOXED_ROLES:
        days = MAX_TIME_BOXED_DAYS if days is None else days
        if days > MAX_TIME_BOXED_DAYS:
            raise ValidationError(f"{request.intended_role.value} access lasts at most {MAX_TIME_BOXED_DAYS} days.")
    if days is not None and days < 1:
        raise ValidationError("Access must last at least one day.")
    return days


def _context(resolved: ResolvedScope, now: datetime) -> AuthorizationContext:
    return AuthorizationContext(now=now, required_scope=resolved.target, scope_ancestors=resolved.ancestors)


def create_invitation(actor: AppUser, request: InvitationRequest, now: datetime) -> IssuedInvitation:
    """Authorize and store the offer, inside the caller's system transaction. The caller then does its own part and
    calls announce_invitation last, which sends it and records it."""
    email = normalize_email_address(request.email)
    try:
        validate_email(email)
    except FieldValidationError:
        raise ValidationError("A valid email address is required.") from None
    misplaced = why_not_in_scope(request.intended_role, request.scope_type)
    if misplaced is not None:
        raise ValidationError(misplaced)
    if request.intended_role in SAFEGUARDING_CLEARED_ROLES:
        raise ValidationError("Invite this person with another role first, then propose a safeguarding appointment.")
    if request.include_descendants and request.scope_type not in EXTENDABLE_SCOPES:
        raise ValidationError("Only an event or committee invitation can include what belongs to it.")
    if not timedelta(minutes=5) <= request.ttl <= MAX_INVITATION_TTL:
        raise ValidationError("An invitation must expire between 5 minutes and 14 days after it is issued.")
    if not request.reason.strip():
        raise ValidationError("A reason is required.")
    days = _days_of_access(request)

    token = secrets.token_urlsafe(32)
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
    refuse_outlasting(
        load_actor(inviter),
        request.intended_role,
        _context(resolved, now),
        now + timedelta(days=days) if days is not None else None,
    )
    refuse_closed_role(request.intended_role, resolved.target.scope_id)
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
        grant_valid_days=days,
        invited_by=inviter,
        approved_by=inviter,
        approval_reason=request.reason.strip(),
        created_at=now,
        expires_at=now + request.ttl,
    )
    return IssuedInvitation(invitation=invitation, token=token, decision=decision)


def announce_invitation(actor: AppUser, issued: IssuedInvitation) -> None:
    invitation, decision = issued.invitation, issued.decision
    enqueue_outbox_event(
        "identity.invitation_issued",
        {
            "invitation_id": str(invitation.pk),
            "email": invitation.email,
            "sealed_token": seal(issued.token, KeyRing.OUTBOX),
        },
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


@in_own_compartment
def issue_invitation(actor: AppUser, request: InvitationRequest, *, now: datetime | None = None) -> IssuedInvitation:
    with rls_transaction(SYSTEM_CONTEXT):
        issued = create_invitation(actor, request, now or timezone.now())
        announce_invitation(actor, issued)
    return issued


AcceptedStep = Callable[[Invitation, AppUser, datetime], None]
_accepted_steps: list[AcceptedStep] = []


def register_accepted_step(step: AcceptedStep) -> None:
    """Runs as the system in the transaction that accepts an invitation, once the account and its access exist.
    It may lock records, and writes no event."""
    _accepted_steps.append(step)


def _access_ends(inviter: AppUser, invitation: Invitation, now: datetime) -> datetime | None:
    """The end the invitation set, or the end of the inviter's own authority when that comes first."""
    offered = None if invitation.grant_valid_days is None else now + timedelta(days=invitation.grant_valid_days)
    resolved = resolve_scope(ScopeType(invitation.scope_type), invitation.scope_id, invitation.scope_ref, stored=True)
    latest = giver_authority_ends(load_whole_actor(inviter), Role(invitation.intended_role), _context(resolved, now))
    return min((end for end in (offered, latest) if end is not None), default=None)


def withdraw_invitation(invitation: Invitation, now: datetime) -> None:
    """The caller has locked it."""
    invitation.revoked_at = now
    invitation.save(update_fields=["revoked_at"])
    record_tombstone(RestoreTombstone.ControlType.INVITATION_REVOKED, invitation.pk, "Invitation revoked", now=now)


def _refuse_closed_place(offered: Invitation) -> None:
    """Whether the place still takes anyone. The holder of a token learns no more than that it is of no use."""
    try:
        refuse_closed_role(Role(offered.intended_role), offered.scope_id)
    except (ConflictError, NotFoundError):
        raise ValidationError(INVALID_INVITATION) from None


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
        if offered is not None:
            hold_scope(offered.scope_id)
            _refuse_closed_place(offered)
        invitation = by_token.select_for_update().first()
        if (
            invitation is None
            or inviter is None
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
            is_resource_pinned=invitation.intended_role == Role.EXTERNAL_GUEST,
            valid_from=now,
            valid_until=_access_ends(inviter, invitation, now),
            approved_by=inviter,
            approval_reason=invitation.approval_reason,
            created_at=now,
        )
        invitation.consumed_at = now
        invitation.consumed_user = user
        invitation.save(update_fields=["consumed_at", "consumed_user"])
        sync_directory_visibility(user, now)
        for step in _accepted_steps:
            step(invitation, user, now)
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
        withdraw_invitation(invitation, now)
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
    now = now or timezone.now()
    authorize(actor, Action.ACCESS_VIEW, AuthorizationContext(now=now))
    known = names_no_hidden_place(actor, now)
    with rls_transaction(SYSTEM_CONTEXT):
        return page.of(Invitation.objects.filter(known).order_by("-created_at", "-id"))

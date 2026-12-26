"""Reopening a closed account under dual control.

An account closes after a restore, or when it asked for a trap record. Two independent custodians must
agree before it opens, and its holder then sets a new password through the emailed link.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime

from allauth.mfa.models import Authenticator
from allauth.mfa.recovery_codes.internal.auth import RecoveryCodes
from allauth.mfa.totp.internal.auth import TOTP
from django.db import IntegrityError, transaction

from apps.identity.domain.policy import Action, AuthorizationContext, PolicyDecision
from apps.identity.models import AppUser, normalize_email_address
from apps.identity.services.authorization import (
    PolicyCheck,
    acting_role,
    authorize,
    authorize_at_terminal,
    authorize_whole_actor,
    has_privileged_role,
    require_current,
)
from apps.identity.services.compartments import in_own_compartment
from apps.identity.services.custody import require_independent, require_settled, require_still_trusted
from apps.identity.services.locking import lock_accounts
from apps.identity.services.restore import accounts_on_hold, record_tombstone
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.models import RestoreTombstone
from apps.platform.services.audit import record_audit_event
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.paging import OffsetPage, Page
from apps.platform.services.ratelimit import check_rate_limit
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.models import RELEASE_TTL, AccountRelease

Status = AccountRelease.Status
CUSTODIAN_ATTEMPTS = 5
CUSTODIAN_WINDOW_SECONDS = 900


def _authorize(check: PolicyCheck, actor: AppUser, target: AppUser, now: datetime) -> PolicyDecision:
    context = AuthorizationContext(now=now, disallow_actor_ids=frozenset({str(target.pk)}))
    decision = check(actor, Action.ACCOUNT_RELEASE, context)
    if has_privileged_role(target, now):
        check(actor, Action.ACCESS_GRANT_PRIVILEGED, context)
    return decision


def _audit(action: str, actor: AppUser, release: AccountRelease, decision: PolicyDecision) -> None:
    record_audit_event(
        action=action,
        resource_type="account_release",
        resource_id=str(release.pk),
        outcome="success",
        actor_id=actor.pk,
        actor_role=acting_role(decision),
        policy_id=decision.policy_id,
        metadata={"user_id": str(release.user_id), "requested_by": str(release.requested_by_id)},
    )


@in_own_compartment
def request_release(
    actor: AppUser, user_id: uuid.UUID, reason: str, *, now: datetime, after_review: bool = False
) -> AccountRelease:
    """``after_review`` confirms that someone looked into an account closed for a reason of its own.

    A restore closes every account, which would otherwise hide those among them."""
    return _request(authorize, actor, user_id, reason, now=now, after_review=after_review)


def _request(
    check: PolicyCheck, actor: AppUser, user_id: uuid.UUID, reason: str, *, now: datetime, after_review: bool
) -> AccountRelease:
    if not reason.strip():
        raise ValidationError("A reason is required.")
    check(actor, Action.ACCOUNT_RELEASE, AuthorizationContext(now=now))
    with rls_transaction(SYSTEM_CONTEXT):
        # Locked, so a request can never be left over from a closure that has already ended.
        accounts = lock_accounts(actor.pk, user_id)
        target = accounts.get(user_id)
        if target is None:
            raise NotFoundError("User not found.")
        decision = _authorize(check, actor, target, now)
        if not target.recovery_pending:
            raise ConflictError("This account is not closed for review.")
        if target.pk in accounts_on_hold() and not after_review:
            raise ConflictError(
                "This account was closed for a reason of its own. Look into it, then confirm that in the request."
            )
        AccountRelease.objects.filter(user=target, status=Status.PENDING, expires_at__lte=now).update(
            status=Status.EXPIRED, decided_at=now
        )
        try:
            with transaction.atomic():
                release = AccountRelease.objects.create(
                    user=target,
                    requested_by=actor,
                    reason=reason.strip(),
                    after_review=after_review,
                    created_at=now,
                    expires_at=now + RELEASE_TTL,
                )
        except IntegrityError:
            raise ConflictError("This account already has a pending release.") from None
        _audit("account_release.request", actor, release, decision)
    return release


def _closed_again_since(release: AccountRelease) -> bool:
    return RestoreTombstone.objects.filter(
        control_type=RestoreTombstone.ControlType.ACCOUNT_HELD,
        target_id=release.user_id,
        applied_at__gt=release.created_at,
    ).exists()


def _reopen(user: AppUser, now: datetime, new_password: str | None) -> None:
    if user.pk in accounts_on_hold():
        # A passkey signs in without a password, and whoever misused the account may have added one.
        Authenticator.objects.filter(user=user).delete()
        user.set_mfa_enrolled(False, now)
        reset = record_tombstone(RestoreTombstone.ControlType.MFA_RESET, user.pk, "Released after review", now=now)
        # Applied here. A later replay on this copy would otherwise retire the password chosen below.
        reset.replayed_at = now
        reset.save(update_fields=["replayed_at"])
    user.recovery_pending = False
    # Whoever caused the closure, or an old backup, may know the previous password.
    user.set_password(new_password)
    user.save(update_fields=["recovery_pending", "password", "updated_at"])
    user.bump_authorization_revision()
    record_tombstone(RestoreTombstone.ControlType.ACCOUNT_RELEASED, user.pk, "Released by two custodians", now=now)
    if new_password is None:
        enqueue_outbox_event("identity.password_reset_required", {"user_id": str(user.pk), "email": user.email})


@in_own_compartment
def decide_release(actor: AppUser, release_id: uuid.UUID, *, approve: bool, now: datetime) -> AccountRelease:
    """The holder of an account that opens sets a new password through an emailed link."""
    return _decide(actor, release_id, approve=approve, now=now)


def _decide(
    actor: AppUser,
    release_id: uuid.UUID,
    *,
    approve: bool,
    now: datetime,
    at_terminal: bool = False,
    new_password: str | None = None,
) -> AccountRelease:
    """``at_terminal`` is only for people whom confirm_custodian() has just confirmed."""
    with rls_transaction(SYSTEM_CONTEXT):
        release = AccountRelease.objects.select_related("user", "requested_by").filter(pk=release_id).first()
    if release is None:
        raise NotFoundError("Release request not found.")
    decision = _authorize(authorize_at_terminal if at_terminal else authorize, actor, release.user, now)
    if approve:
        requester, action = release.requested_by, Action.ACCOUNT_RELEASE
        require_independent(actor, action, requester, action, now=now)
        still_may = authorize_at_terminal if at_terminal else authorize_whole_actor
        _authorize(still_may, requester, release.user, now)
        if has_privileged_role(release.user, now):
            for person in (actor, requester):
                require_settled(person, Action.ACCESS_GRANT_PRIVILEGED, now=now)
    with rls_transaction(SYSTEM_CONTEXT):
        accounts = lock_accounts(actor.pk, release.requested_by_id, release.user_id)
        if not at_terminal:
            require_current(actor, accounts.get(actor.pk))
        user = accounts[release.user_id]
        release = AccountRelease.objects.select_for_update().get(pk=release_id)
        status = release.status_at(now)
        if status != Status.PENDING:
            raise ConflictError(f"This release request is {status}.")
        if approve:
            if not user.recovery_pending:
                raise ConflictError("This account is not closed for review.")
            if _closed_again_since(release):
                raise ConflictError("This account was closed again after this request. Make a new one.")
            # A later replay can bring in an older closure that nobody knew of when the release was requested.
            if user.pk in accounts_on_hold() and not release.after_review:
                raise ConflictError(
                    "This account was closed for a reason of its own. Make a new request that confirms the review."
                )
            # At the terminal both custodians have just proved who they are; a restore closed their accounts too.
            if not at_terminal:
                require_still_trusted(release.requested_by)
            _reopen(user, now, new_password)
        release.status = Status.APPROVED if approve else Status.REJECTED
        release.decided_by = actor
        release.decided_at = now
        release.save(update_fields=["status", "decided_by", "decided_at"])
        _audit("account_release.approve" if approve else "account_release.reject", actor, release, decision)
    return release


@in_own_compartment
def list_releases(actor: AppUser, page: Page, *, now: datetime) -> OffsetPage[AccountRelease]:
    authorize(actor, Action.ACCOUNT_RELEASE, AuthorizationContext(now=now))
    with rls_transaction(SYSTEM_CONTEXT):
        return page.of(AccountRelease.objects.order_by("-created_at", "-id"))


def _code_is_valid(user: AppUser, code: str) -> bool:
    enrolled = {item.type: item for item in Authenticator.objects.filter(user=user)}
    totp = enrolled.get(Authenticator.Type.TOTP)
    recovery = enrolled.get(Authenticator.Type.RECOVERY_CODES)
    return bool((totp and TOTP(totp).validate_code(code)) or (recovery and RecoveryCodes(recovery).validate_code(code)))


def confirm_custodian(email: str, password: str, code: str) -> AppUser:
    """Prove a custodian is present at the terminal, for when no account can sign in.

    A closed account is accepted, since a restore closes them all, but never one that was closed for
    asking for a trap record.
    """
    refused = PermissionDeniedError("These details do not identify a custodian.")
    email = normalize_email_address(email)
    if not check_rate_limit(f"custodian:{email}", CUSTODIAN_ATTEMPTS, CUSTODIAN_WINDOW_SECONDS):
        raise PermissionDeniedError("Too many attempts for this custodian. Wait fifteen minutes.")
    with rls_transaction(SYSTEM_CONTEXT):
        user = AppUser.objects.filter(email=email).first()
        if user is None or not user.is_active or user.deactivated_at is not None or user.pk in accounts_on_hold():
            raise refused
        if not user.check_password(password) or not _code_is_valid(user, code):
            raise refused
    return user


def release_at_terminal(
    present: Sequence[AppUser],
    emails: Sequence[str],
    reason: str,
    *,
    now: datetime,
    after_review: bool = False,
    new_passwords: Mapping[uuid.UUID, str],
) -> list[AccountRelease]:
    """Reopen every account named, or none. ``present`` were all confirmed by confirm_custodian().

    Together, because the first one released could otherwise not take part again: its password is retired,
    and a link by email may not reach anyone while the system is down."""
    releases = []
    custodians = {person.pk: person for person in present}
    wanted = {normalize_email_address(email) for email in emails}
    with transaction.atomic():
        with rls_transaction(SYSTEM_CONTEXT):
            found = dict(AppUser.objects.filter(email__in=wanted).values_list("email", "pk"))
            if unknown := sorted(wanted - found.keys()):
                raise NotFoundError(f"No account has the address {unknown[0]}.")
            # All at once: one account at a time, two terminals could each wait for the other.
            accounts = lock_accounts(*custodians, *found.values())
        for target in sorted((accounts[pk] for pk in found.values()), key=lambda user: user.pk):
            others = [person for pk, person in sorted(custodians.items()) if pk != target.pk]
            if len(others) < 2:
                raise ConflictError(f"Two custodians other than {target.email} must be present to release it.")
            release = _request(authorize_at_terminal, others[0], target.pk, reason, now=now, after_review=after_review)
            releases.append(
                _decide(
                    others[1],
                    release.pk,
                    approve=True,
                    now=now,
                    at_terminal=True,
                    new_password=new_passwords.get(target.pk),
                )
            )
    return releases

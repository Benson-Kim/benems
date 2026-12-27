"""First System Admin for an installation that has none. Safe to run again: it never duplicates the account
or its access and never changes an existing password."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime

from allauth.account.models import EmailAddress
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as FieldValidationError
from django.db import connection
from django.db.models import Q, QuerySet

from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant, normalize_email_address
from apps.identity.services.locking import lock_accounts, lock_admin_roster
from apps.identity.services.mfa import require_passkey
from apps.identity.services.restore import record_tombstone
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.models import RestoreTombstone
from apps.platform.services.audit import record_audit_event
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction


@dataclass(frozen=True, slots=True)
class BootstrapResult:
    user: AppUser
    created_user: bool
    created_grant: bool
    granted_safeguarding: bool = False


@contextmanager
def without_an_approver() -> Iterator[None]:
    """The database refuses access that nobody approved, except inside this block."""
    if connection.vendor != "postgresql":
        yield
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config('app.bootstrap_grant', 'on', true)")
        yield
        cursor.execute("SELECT set_config('app.bootstrap_grant', '', true)")


def _live_admin_grants(now: datetime) -> QuerySet[RoleGrant]:
    return RoleGrant.objects.filter(
        Q(valid_until__isnull=True) | Q(valid_until__gt=now),
        role=Role.SYSTEM_ADMIN.value,
        scope_type=ScopeType.ORGANIZATION.value,
        revoked_at__isnull=True,
        valid_from__lte=now,
        user__is_active=True,
        user__deactivated_at__isnull=True,
        user__recovery_pending=False,
    )


def _retire(grants: list[RoleGrant], accounts: dict[uuid.UUID, AppUser], now: datetime) -> None:
    for grant in grants:
        grant.close("Replaced by a new first administrator.", now)
        accounts[grant.user_id].bump_authorization_revision()
        record_tombstone(RestoreTombstone.ControlType.GRANT_REVOKED, grant.pk, "Replaced", now=now)


def bootstrap_admin(
    email: str, password: str | None, *, now: datetime, safeguarding: bool = False, retire_others: bool = False
) -> BootstrapResult:
    """Create the account (needs ``password``) or reuse it, and ensure a live org-wide System Admin grant.

    Refused while someone else is a System Admin: they can appoint others, and nobody approves what this gives.
    ``retire_others`` ends their role instead, for when none of them can sign in any more or has the clearance.
    ``safeguarding`` gives explicit safeguarding clearance with it. Only a cleared custodian can approve a
    safeguarding appointment, so the first one needs an administrator created this way.
    The account must enrol a passkey before it can do anything else.
    """
    email = normalize_email_address(email)
    if "@" not in email:
        raise ValidationError("A valid email address is required.")
    with rls_transaction(SYSTEM_CONTEXT):
        lock_admin_roster()
        existing = AppUser.objects.filter(email=email).values_list("pk", flat=True).first()
        accounts = lock_accounts(existing, *_live_admin_grants(now).values_list("user_id", flat=True))
        user = accounts.get(existing) if existing is not None else None
        live_grants = list(_live_admin_grants(now).select_for_update(of=("self",)).order_by("pk"))
        live_grant = next((grant for grant in live_grants if grant.user_id == existing), None)
        others = [grant for grant in live_grants if grant.user_id != existing]
        needs_grant = live_grant is None or (safeguarding and not live_grant.has_safeguarding_grant)
        if needs_grant and others and not retire_others:
            raise ConflictError("Someone else is already a System Admin. Ask them to give this access.")
        created_user = user is None
        if user is None:
            if not password:
                raise ValidationError("A password is required to create the administrator.")
            try:
                validate_password(password, user=AppUser(email=email))
            except FieldValidationError as exc:
                raise ValidationError("Choose a stronger password.", details={"password": list(exc.messages)}) from None
            user = AppUser.objects.create_user(
                email, password, must_enroll_mfa=True, requires_passkey=True, created_at=now
            )
            EmailAddress.objects.create(user=user, email=email, verified=True, primary=True)
        elif user.access_refusal() is not None:
            raise ValidationError("That account is disabled; re-enable it through a reviewed change instead.")
        require_passkey(user, now)
        created_grant = live_grant is None
        retired = others if needs_grant else []
        _retire(retired, accounts, now)
        granted_safeguarding = safeguarding and needs_grant
        if live_grant is not None and needs_grant:
            # Clearance cannot be added to a grant, so a new one takes its place.
            live_grant.close("Replaced to add safeguarding clearance.", now)
            record_tombstone(RestoreTombstone.ControlType.GRANT_REVOKED, live_grant.pk, "Replaced", now=now)
        if needs_grant:
            RoleGrant.objects.filter(
                user=user,
                role=Role.SYSTEM_ADMIN.value,
                scope_type=ScopeType.ORGANIZATION.value,
                revoked_at__isnull=True,
                valid_until__lte=now,
            ).update(revoked_at=now, revocation_reason="Expired.")
            with without_an_approver():
                RoleGrant.objects.create(
                    user=user,
                    role=Role.SYSTEM_ADMIN.value,
                    scope_type=ScopeType.ORGANIZATION.value,
                    has_safeguarding_grant=safeguarding,
                    valid_from=now,
                    approval_reason="Bootstrap administrator.",
                    created_at=now,
                )
            user.bump_authorization_revision()
        if created_user or created_grant or granted_safeguarding:
            record_audit_event(
                action="user.bootstrap_admin",
                resource_type="user",
                resource_id=str(user.pk),
                outcome="success",
                actor_role="system",
                metadata={
                    "created_user": created_user,
                    "created_grant": created_grant,
                    "granted_safeguarding": granted_safeguarding,
                    "retired_grants": [str(grant.pk) for grant in retired],
                },
            )
    return BootstrapResult(
        user=user, created_user=created_user, created_grant=created_grant, granted_safeguarding=granted_safeguarding
    )

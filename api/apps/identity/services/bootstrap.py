"""First System Admin for an empty installation. Safe to run again: it never duplicates the account
or its grant and never changes an existing password."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from allauth.account.models import EmailAddress
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as FieldValidationError

from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant, normalize_email_address
from apps.identity.services.locking import lock_accounts
from apps.identity.services.mfa import require_passkey
from apps.platform.domain.errors import ValidationError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction


@dataclass(frozen=True, slots=True)
class BootstrapResult:
    user: AppUser
    created_user: bool
    created_grant: bool
    granted_safeguarding: bool = False


def bootstrap_admin(email: str, password: str | None, *, now: datetime, safeguarding: bool = False) -> BootstrapResult:
    """Create the account (needs ``password``) or reuse it, and ensure a live org-wide System Admin grant.

    ``safeguarding`` adds explicit safeguarding clearance to that grant. Only a cleared approver can
    assign a Safeguarding focal point, so the first one needs an administrator created this way.
    The account must enrol a passkey before it can do anything else.
    """
    email = normalize_email_address(email)
    if "@" not in email:
        raise ValidationError("A valid email address is required.")
    with rls_transaction(SYSTEM_CONTEXT):
        existing = AppUser.objects.filter(email=email).values_list("pk", flat=True).first()
        user = lock_accounts(existing).get(existing) if existing is not None else None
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
        live_grant = (
            RoleGrant.objects.select_for_update()
            .filter(
                user=user,
                role=Role.SYSTEM_ADMIN.value,
                scope_type=ScopeType.ORGANIZATION.value,
                revoked_at__isnull=True,
                valid_from__lte=now,
            )
            .exclude(valid_until__lte=now)
            .first()
        )
        created_grant = live_grant is None
        granted_safeguarding = False
        if live_grant is None:
            RoleGrant.objects.filter(
                user=user,
                role=Role.SYSTEM_ADMIN.value,
                scope_type=ScopeType.ORGANIZATION.value,
                revoked_at__isnull=True,
                valid_until__lte=now,
            ).update(revoked_at=now, revocation_reason="Expired.")
            RoleGrant.objects.create(
                user=user,
                role=Role.SYSTEM_ADMIN.value,
                scope_type=ScopeType.ORGANIZATION.value,
                has_safeguarding_grant=safeguarding,
                valid_from=now,
                approval_reason="Bootstrap administrator.",
                created_at=now,
            )
            granted_safeguarding = safeguarding
            user.bump_authorization_revision()
        elif safeguarding and not live_grant.has_safeguarding_grant:
            live_grant.has_safeguarding_grant = True
            live_grant.save(update_fields=["has_safeguarding_grant"])
            granted_safeguarding = True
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
                },
            )
    return BootstrapResult(
        user=user, created_user=created_user, created_grant=created_grant, granted_safeguarding=granted_safeguarding
    )

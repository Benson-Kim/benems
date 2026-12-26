"""Who may see other people's names. An account without a staff role sees only the people it deals with directly."""

from __future__ import annotations

from datetime import datetime

from django.db.models import Q

from apps.identity.domain.roles import EXTERNAL_ROLES, DirectoryVisibility
from apps.identity.models import AppUser, RoleGrant
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction


def _is_staff(user: AppUser, now: datetime) -> bool:
    return (
        RoleGrant.objects.filter(
            Q(valid_until__isnull=True) | Q(valid_until__gt=now),
            user=user,
            revoked_at__isnull=True,
            valid_from__lte=now,
        )
        .exclude(role__in=[role.value for role in EXTERNAL_ROLES])
        .exists()
    )


def sync_directory_visibility(user: AppUser, now: datetime) -> None:
    """Call after a change to someone's access, inside its system transaction and with their account locked."""
    wanted = DirectoryVisibility.STANDARD if _is_staff(user, now) else DirectoryVisibility.RESTRICTED
    if user.directory_visibility != wanted.value:
        user.directory_visibility = wanted.value
        user.save(update_fields=["directory_visibility", "updated_at"])


def sees_directory(user: AppUser, now: datetime) -> bool:
    """A staff role can end by itself, so the stored setting alone does not decide."""
    with rls_transaction(SYSTEM_CONTEXT):
        return user.directory_visibility == DirectoryVisibility.STANDARD and _is_staff(user, now)

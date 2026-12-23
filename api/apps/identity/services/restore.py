"""Restore controls: security changes made after the last backup are replayed after a restore.

Each deactivation, grant revocation, session revocation and MFA reset writes a RestoreTombstone. After a restore,
replay_restore_controls() re-applies every tombstone; applying one twice changes nothing.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from allauth.mfa.models import Authenticator

from apps.identity.models import AppUser, RoleGrant, UserSession
from apps.platform.models import RestoreTombstone
from apps.platform.services.audit import record_audit_event
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction


def record_tombstone(control_type: str, target_id: uuid.UUID, reason: str, *, now: datetime) -> RestoreTombstone:
    if control_type not in RestoreTombstone.ControlType.values:
        raise ValueError(f"Unknown restore control {control_type!r}.")
    with rls_transaction(SYSTEM_CONTEXT):
        return RestoreTombstone.objects.create(
            control_type=control_type, target_id=target_id, reason=reason[:255], applied_at=now
        )


@dataclass(frozen=True, slots=True)
class ReplaySummary:
    tombstones: int
    users_deactivated: int
    grants_revoked: int
    sessions_revoked: int
    mfa_resets: int
    missing_targets: int

    def as_dict(self) -> dict[str, int]:
        return {
            "tombstones": self.tombstones,
            "users_deactivated": self.users_deactivated,
            "grants_revoked": self.grants_revoked,
            "sessions_revoked": self.sessions_revoked,
            "mfa_resets": self.mfa_resets,
            "missing_targets": self.missing_targets,
        }


def _replay_user(target_id: uuid.UUID, now: datetime) -> tuple[bool, int, bool]:
    user = AppUser.objects.select_for_update().filter(pk=target_id).first()
    if user is None:
        return False, 0, True
    changed = user.is_active or user.deactivated_at is None
    if changed:
        user.is_active = False
        user.deactivated_at = user.deactivated_at or now
        user.save(update_fields=["is_active", "deactivated_at", "updated_at"])
        user.bump_authorization_revision()
    revoked = 0
    for session in UserSession.objects.select_for_update().filter(user=user, revoked_at__isnull=True):
        session.revoke("restore_replay", now)
        revoked += 1
    return changed, revoked, False


def _replay_grant(target_id: uuid.UUID, now: datetime) -> tuple[bool, bool]:
    grant = RoleGrant.objects.select_for_update().select_related("user").filter(pk=target_id).first()
    if grant is None:
        return False, True
    if grant.revoked_at is not None:
        return False, False
    grant.revoked_at = now
    grant.revocation_reason = grant.revocation_reason or "Re-applied after a restore."
    grant.save(update_fields=["revoked_at", "revocation_reason"])
    grant.user.bump_authorization_revision()
    return True, False


def _replay_session(target_id: uuid.UUID, now: datetime) -> tuple[bool, bool]:
    session = UserSession.objects.select_for_update().filter(pk=target_id).first()
    if session is None:
        return False, True
    if session.revoked_at is not None:
        return False, False
    session.revoke("restore_replay", now)
    return True, False


def _replay_mfa_reset(target_id: uuid.UUID, applied_at: datetime, now: datetime) -> tuple[bool, int, bool]:
    """Remove authenticators enrolled before the reset; ones added after it are the holder's new ones."""
    user = AppUser.objects.select_for_update().filter(pk=target_id).first()
    if user is None:
        return False, 0, True
    removed, _ = Authenticator.objects.filter(user=user, created_at__lte=applied_at).delete()
    if not removed:
        return False, 0, False
    if not Authenticator.objects.filter(user=user, type__in=user.mfa_authenticator_types()).exists():
        user.set_mfa_enrolled(False, now)
    user.set_unusable_password()
    user.save(update_fields=["password", "updated_at"])
    user.bump_authorization_revision()
    revoked = 0
    for session in UserSession.objects.select_for_update().filter(user=user, revoked_at__isnull=True):
        session.revoke("restore_replay", now)
        revoked += 1
    return True, revoked, False


def replay_restore_controls(*, now: datetime) -> ReplaySummary:
    users = grants = sessions = resets = missing = 0
    with rls_transaction(SYSTEM_CONTEXT):
        tombstones = list(RestoreTombstone.objects.select_for_update().order_by("applied_at", "id"))
        for tombstone in tombstones:
            if tombstone.control_type == RestoreTombstone.ControlType.USER_DEACTIVATED:
                changed, revoked, absent = _replay_user(tombstone.target_id, now)
                users += int(changed)
                sessions += revoked
            elif tombstone.control_type == RestoreTombstone.ControlType.GRANT_REVOKED:
                changed, absent = _replay_grant(tombstone.target_id, now)
                grants += int(changed)
            elif tombstone.control_type == RestoreTombstone.ControlType.MFA_RESET:
                changed, revoked, absent = _replay_mfa_reset(tombstone.target_id, tombstone.applied_at, now)
                resets += int(changed)
                sessions += revoked
            else:
                changed, absent = _replay_session(tombstone.target_id, now)
                sessions += int(changed)
            missing += int(absent)
            tombstone.replayed_at = now
            tombstone.save(update_fields=["replayed_at"])
        summary = ReplaySummary(
            tombstones=len(tombstones),
            users_deactivated=users,
            grants_revoked=grants,
            sessions_revoked=sessions,
            mfa_resets=resets,
            missing_targets=missing,
        )
        record_audit_event(
            action="restore.replay_controls",
            resource_type="restore",
            outcome="success",
            actor_role="system",
            metadata=summary.as_dict(),
        )
    return summary

"""Restore controls: security changes made after the last backup are replayed after a restore.

Each deactivation, revocation and MFA reset writes a RestoreTombstone in the same transaction. A restored
database has lost the ones written after its backup together with their effects, so a complete replay needs
the copy kept outside it (see read_tombstones). Applying a tombstone twice changes nothing.
"""

from __future__ import annotations

import json
import uuid
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Annotated

from allauth.mfa.models import Authenticator
from django.db.models import F
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter

from apps.identity.models import AppUser, Invitation, RoleGrant
from apps.identity.models import UserSession as Session
from apps.identity.services.locking import lock_admin_roster
from apps.identity.services.mfa import refresh_enrolment
from apps.platform.domain.errors import ValidationError
from apps.platform.models import RestoreTombstone
from apps.platform.services.audit import record_audit_event
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

Control = RestoreTombstone.ControlType
REPLAY_REASON = "restore_replay"


def record_tombstone(control_type: str, target_id: uuid.UUID, reason: str, *, now: datetime) -> RestoreTombstone:
    if control_type not in Control.values:
        raise ValueError(f"Unknown restore control {control_type!r}.")
    with rls_transaction(SYSTEM_CONTEXT):
        return RestoreTombstone.objects.create(
            control_type=control_type, target_id=target_id, reason=reason[:255], applied_at=now
        )


class ExternalTombstone(BaseModel):
    """One entry of the copy kept outside the database: a JSON array of the tombstone table's columns."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: uuid.UUID
    control_type: Control
    target_id: uuid.UUID
    reason: Annotated[str, Field(max_length=255)] = ""
    applied_at: AwareDatetime


_TOMBSTONES = TypeAdapter(list[ExternalTombstone])


def read_tombstones(path: Path) -> list[ExternalTombstone]:
    """Every entry or an error: a copy that is partly unreadable proves nothing about the rest."""
    try:
        return _TOMBSTONES.validate_python(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        # The library's message quotes the file's content, which belongs in no log.
        raise ValidationError(f"{path.name} is not a readable list of restore tombstones.") from exc


@dataclass(slots=True)
class ReplaySummary:
    tombstones: int = 0
    imported: int = 0
    missing_from_source: int = 0
    source_is_complete: bool = False
    missing_targets: int = 0
    applied: Counter[str] = field(default_factory=Counter)
    sessions_revoked: int = 0
    accounts_held: int = 0
    accounts_released: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "tombstones": self.tombstones,
            "imported": self.imported,
            "missing_from_source": self.missing_from_source,
            "users_deactivated": self.applied[Control.USER_DEACTIVATED],
            "grants_revoked": self.applied[Control.GRANT_REVOKED],
            "invitations_revoked": self.applied[Control.INVITATION_REVOKED],
            "sessions_revoked": self.sessions_revoked,
            "mfa_resets": self.applied[Control.MFA_RESET],
            "missing_targets": self.missing_targets,
            "accounts_held": self.accounts_held,
            "accounts_released": self.accounts_released,
        }


class _TargetMissing(Exception):
    """The backup is older than the target, so there is nothing to undo."""


def _lock_every_account() -> None:
    """Controls are replayed in the order they were made, which is no order to lock accounts in."""
    lock_admin_roster()
    list(AppUser.objects.select_for_update(no_key=True).order_by("pk").values_list("pk", flat=True))


def _account(account_id: uuid.UUID) -> AppUser:
    user = AppUser.objects.filter(pk=account_id).first()
    if user is None:
        raise _TargetMissing
    return user


def _end_sessions(user: AppUser, now: datetime) -> int:
    ended = 0
    for session in Session.objects.select_for_update().filter(user=user, revoked_at__isnull=True).order_by("pk"):
        session.revoke(REPLAY_REASON, now)
        ended += 1
    return ended


def _replay_user(tombstone: RestoreTombstone, summary: ReplaySummary, now: datetime) -> bool:
    user = _account(tombstone.target_id)
    summary.sessions_revoked += _end_sessions(user, now)
    if not user.is_active and user.deactivated_at is not None:
        return False
    user.is_active = False
    user.deactivated_at = user.deactivated_at or now
    user.save(update_fields=["is_active", "deactivated_at", "updated_at"])
    user.bump_authorization_revision()
    return True


def _replay_grant(tombstone: RestoreTombstone, summary: ReplaySummary, now: datetime) -> bool:
    holder_id = RoleGrant.objects.filter(pk=tombstone.target_id).values_list("user_id", flat=True).first()
    if holder_id is None:
        raise _TargetMissing
    holder = _account(holder_id)
    grant = RoleGrant.objects.select_for_update().get(pk=tombstone.target_id)
    if grant.revoked_at is not None:
        return False
    grant.close("Re-applied after a restore.", now)
    holder.bump_authorization_revision()
    return True


def _replay_session(tombstone: RestoreTombstone, summary: ReplaySummary, now: datetime) -> bool:
    session = Session.objects.select_for_update().filter(pk=tombstone.target_id).first()
    if session is None:
        raise _TargetMissing
    if session.revoked_at is not None:
        return False
    session.revoke(REPLAY_REASON, now)
    summary.sessions_revoked += 1
    return True


def _replay_invitation(tombstone: RestoreTombstone, summary: ReplaySummary, now: datetime) -> bool:
    invitation = Invitation.objects.select_for_update().filter(pk=tombstone.target_id).first()
    if invitation is None:
        raise _TargetMissing
    if invitation.revoked_at is not None or invitation.consumed_at is not None:
        return False
    invitation.revoked_at = now
    invitation.save(update_fields=["revoked_at"])
    return True


def _replay_mfa_reset(tombstone: RestoreTombstone, summary: ReplaySummary, now: datetime) -> bool:
    """Remove authenticators enrolled before the reset and retire the password it retired; anything
    enrolled after it is the holder's own. An account restored without any authenticator still has its old
    password, so it is reset too, once."""
    user = _account(tombstone.target_id)
    held = Authenticator.objects.filter(user=user)
    removed, _ = held.filter(created_at__lte=tombstone.applied_at).delete()
    never_replayed = tombstone.replayed_at is None and not held.exists() and user.has_usable_password()
    if not removed and not never_replayed:
        return False
    refresh_enrolment(user, now)
    user.set_unusable_password()
    user.save(update_fields=["password", "updated_at"])
    user.bump_authorization_revision()
    summary.sessions_revoked += _end_sessions(user, now)
    return True


_REPLAYS: dict[str, Callable[[RestoreTombstone, ReplaySummary, datetime], bool]] = {
    Control.USER_DEACTIVATED: _replay_user,
    Control.GRANT_REVOKED: _replay_grant,
    Control.SESSION_REVOKED: _replay_session,
    Control.INVITATION_REVOKED: _replay_invitation,
    Control.MFA_RESET: _replay_mfa_reset,
}


def _import(external: Iterable[ExternalTombstone], summary: ReplaySummary) -> None:
    entries = {entry.id: entry for entry in external}
    known = set(RestoreTombstone.objects.values_list("pk", flat=True))
    missing = [RestoreTombstone(**entry.model_dump()) for pk, entry in entries.items() if pk not in known]
    RestoreTombstone.objects.bulk_create(missing, batch_size=500)
    summary.imported = len(missing)
    # A copy that is empty, or lacks a control the backup itself has, is older than the backup. Ended sessions
    # do not count: a closed account's browser records one when it is refused, and opening ends them all.
    lasting = RestoreTombstone.objects.exclude(control_type=Control.SESSION_REVOKED)
    summary.missing_from_source = lasting.exclude(pk__in=entries).count()
    summary.source_is_complete = bool(entries) and not summary.missing_from_source


def _audit(action: str, summary: ReplaySummary, outcome: str = "success") -> None:
    record_audit_event(
        action=action, resource_type="restore", outcome=outcome, actor_role="system", metadata=summary.as_dict()
    )


def replay_restore_controls(*, now: datetime, external: Iterable[ExternalTombstone] | None = None) -> ReplaySummary:
    """Re-apply every tombstone, those of ``external`` included. When ``external`` holds everything the
    database does, accounts that hold_unproven_accounts() closed are opened again."""
    summary = ReplaySummary()
    with rls_transaction(SYSTEM_CONTEXT):
        _lock_every_account()
        if external is not None:
            _import(external, summary)
        for tombstone in RestoreTombstone.objects.select_for_update().order_by("applied_at", "id"):
            summary.tombstones += 1
            try:
                applied = _REPLAYS[tombstone.control_type](tombstone, summary, now)
            except _TargetMissing:
                summary.missing_targets += 1
            else:
                summary.applied[tombstone.control_type] += int(applied)
            tombstone.replayed_at = now
            tombstone.save(update_fields=["replayed_at"])
        if summary.source_is_complete:
            # The new revision ends any session opened while the account was closed.
            summary.accounts_released = AppUser.objects.filter(recovery_pending=True).update(
                recovery_pending=False, authorization_revision=F("authorization_revision") + 1, updated_at=now
            )
        _audit("restore.replay_controls", summary)
    return summary


def hold_unproven_accounts(*, now: datetime) -> ReplaySummary:
    """Close every account until a replay with the outside copy proves which ones may be open."""
    summary = ReplaySummary()
    with rls_transaction(SYSTEM_CONTEXT):
        _lock_every_account()
        summary.accounts_held = AppUser.objects.filter(recovery_pending=False).update(
            recovery_pending=True, authorization_revision=F("authorization_revision") + 1, updated_at=now
        )
        _audit("restore.hold_accounts", summary)
    return summary

"""Restore controls: security changes made after the last backup are replayed after a restore.

Each deactivation, revocation, reset, hold or erasure writes a RestoreTombstone, copied to a store outside the
database. A restored database has lost the ones written after its backup together with their effects, so a
replay first brings back the copies. A replay only ever closes access, and applying a control twice changes
nothing: accounts reopen one by one, when two custodians agree.
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from allauth.mfa.models import Authenticator
from django.db.models import F

from apps.identity.models import AppUser, Invitation, RoleGrant
from apps.identity.models import UserSession as Session
from apps.identity.services.locking import lock_admin_roster
from apps.identity.services.mfa import held_second_factors, refresh_enrolment
from apps.platform.models import RestoreTombstone
from apps.platform.services.audit import record_audit_event
from apps.platform.services.durable_store import DurableStore
from apps.platform.services.restore_controls import export_after_commit, import_controls
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

Control = RestoreTombstone.ControlType
REPLAY_REASON = "restore_replay"
# Applies one control owned by another app; returns whether it changed anything.
ControlHandler = Callable[[RestoreTombstone, datetime], bool]
_HANDLERS: dict[str, ControlHandler] = {}


def register_control_handler(control_type: str, handler: ControlHandler) -> None:
    _HANDLERS[control_type] = handler


def record_tombstone(
    control_type: str,
    target_id: uuid.UUID,
    reason: str,
    *,
    now: datetime,
    target_kind: str = "",
    details: Sequence[Mapping[str, str]] = (),
) -> RestoreTombstone:
    if control_type not in Control.values:
        raise ValueError(f"Unknown restore control {control_type!r}.")
    with rls_transaction(SYSTEM_CONTEXT):
        control = RestoreTombstone.objects.create(
            control_type=control_type,
            target_id=target_id,
            target_kind=target_kind,
            reason=reason[:255],
            applied_at=now,
            details=[dict(item) for item in details],
        )
        export_after_commit(control)
    return control


def authenticator_reference(authenticator: Authenticator) -> uuid.UUID:
    """Names one enrolment. Row numbers are reused after a restore, so they cannot."""
    enrolment = f"{authenticator.user_id}:{authenticator.type}:{authenticator.created_at.isoformat()}"
    return uuid.uuid5(uuid.NAMESPACE_OID, enrolment)


@dataclass(slots=True)
class ReplaySummary:
    tombstones: int = 0
    imported: int = 0
    missing_from_source: int = 0
    # The copy has everything the restored database has. It may still lack what was made after it was written.
    source_is_complete: bool = False
    missing_targets: int = 0
    applied: Counter[str] = field(default_factory=Counter)
    sessions_revoked: int = 0
    accounts_held: int = 0
    authenticators_removed: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "tombstones": self.tombstones,
            "imported": self.imported,
            "missing_from_source": self.missing_from_source,
            "source_is_complete": self.source_is_complete,
            "users_deactivated": self.applied[Control.USER_DEACTIVATED],
            "grants_revoked": self.applied[Control.GRANT_REVOKED],
            "invitations_revoked": self.applied[Control.INVITATION_REVOKED],
            "sessions_revoked": self.sessions_revoked,
            "mfa_resets": self.applied[Control.MFA_RESET],
            "missing_targets": self.missing_targets,
            "accounts_held": self.accounts_held,
            "authenticators_removed": self.authenticators_removed,
            "other_controls": sum(self.applied[control_type] for control_type in _HANDLERS),
        }

    @property
    def changes(self) -> int:
        """How much this replay altered, which is nothing when it repeats an earlier one."""
        return self.imported + self.authenticators_removed + self.sessions_revoked + sum(self.applied.values())


class _TargetMissing(Exception):
    """The backup is older than the target, so there is nothing to undo."""


def lock_every_account() -> None:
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


def _replay_hold(tombstone: RestoreTombstone, summary: ReplaySummary, now: datetime) -> bool:
    user = _account(tombstone.target_id)
    # One released since stays as it is: a restore closes every account on its own.
    if user.recovery_pending or user.pk not in accounts_on_hold():
        return False
    user.recovery_pending = True
    user.save(update_fields=["recovery_pending", "updated_at"])
    user.bump_authorization_revision()
    summary.accounts_held += 1
    summary.sessions_revoked += _end_sessions(user, now)
    return True


def _nothing_to_replay(tombstone: RestoreTombstone, summary: ReplaySummary, now: datetime) -> bool:
    return False


def _remove_authenticators(summary: ReplaySummary, now: datetime) -> None:
    """All at once: finding the one a control names means computing the name of every authenticator."""
    named = set(
        RestoreTombstone.objects.filter(control_type=Control.AUTHENTICATOR_REMOVED).values_list("target_id", flat=True)
    )
    if not named:
        return
    for authenticator in Authenticator.objects.order_by("user_id", "pk"):
        if authenticator_reference(authenticator) not in named:
            continue
        user = _account(authenticator.user_id)
        authenticator.delete()
        refresh_enrolment(user, now)
        if not held_second_factors(user):
            user.set_unusable_password()
            user.save(update_fields=["password", "updated_at"])
        user.bump_authorization_revision()
        summary.authenticators_removed += 1


def accounts_on_hold() -> set[uuid.UUID]:
    """Accounts whose latest hold has not been released. Independent of the accounts' own state."""
    kinds = (Control.ACCOUNT_HELD, Control.ACCOUNT_RELEASED)
    with rls_transaction(SYSTEM_CONTEXT):
        controls = RestoreTombstone.objects.filter(control_type__in=kinds).order_by("applied_at", "id")
        latest = dict(controls.values_list("target_id", "control_type"))
    return {target for target, control_type in latest.items() if control_type == Control.ACCOUNT_HELD}


_REPLAYS: dict[str, Callable[[RestoreTombstone, ReplaySummary, datetime], bool]] = {
    Control.USER_DEACTIVATED: _replay_user,
    Control.GRANT_REVOKED: _replay_grant,
    Control.SESSION_REVOKED: _replay_session,
    Control.INVITATION_REVOKED: _replay_invitation,
    Control.MFA_RESET: _replay_mfa_reset,
    Control.ACCOUNT_HELD: _replay_hold,
    # Read by _replay_hold, and applied by _remove_authenticators.
    Control.ACCOUNT_RELEASED: _nothing_to_replay,
    Control.AUTHENTICATOR_REMOVED: _nothing_to_replay,
}


def _replay(tombstone: RestoreTombstone, summary: ReplaySummary, now: datetime) -> bool:
    if handler := _HANDLERS.get(tombstone.control_type):
        return handler(tombstone, now)
    if own := _REPLAYS.get(tombstone.control_type):
        return own(tombstone, summary, now)
    raise RuntimeError(f"Nothing replays the restore control {tombstone.control_type!r}.")


def _compare_with_copies(copied: frozenset[uuid.UUID], summary: ReplaySummary) -> None:
    # Ended sessions do not count: a closed account's browser records one when it is refused.
    lasting = RestoreTombstone.objects.exclude(control_type=Control.SESSION_REVOKED).values_list("pk", flat=True)
    summary.missing_from_source = len(set(lasting) - copied)
    summary.source_is_complete = bool(copied) and not summary.missing_from_source


def _audit(action: str, summary: ReplaySummary, outcome: str = "success") -> None:
    record_audit_event(
        action=action, resource_type="restore", outcome=outcome, actor_role="system", metadata=summary.as_dict()
    )


def replay_restore_controls(*, now: datetime, store: DurableStore | None = None) -> ReplaySummary:
    """Re-apply every control, first adding the ones only ``store`` still has. Opens no account."""
    summary = ReplaySummary()
    copies = import_controls(store, now=now) if store is not None else None
    with rls_transaction(SYSTEM_CONTEXT):
        lock_every_account()
        if copies is not None:
            summary.imported = copies.added
            _compare_with_copies(copies.found, summary)
        _remove_authenticators(summary, now)
        for tombstone in RestoreTombstone.objects.select_for_update().order_by("applied_at", "id"):
            summary.tombstones += 1
            try:
                applied = _replay(tombstone, summary, now)
            except _TargetMissing:
                summary.missing_targets += 1
            else:
                summary.applied[tombstone.control_type] += int(applied)
            tombstone.replayed_at = now
            tombstone.save(update_fields=["replayed_at"])
        _audit("restore.replay_controls", summary)
    return summary


def hold_unproven_accounts(*, now: datetime) -> ReplaySummary:
    """Close every account. Each one opens again when two custodians agree."""
    summary = ReplaySummary()
    with rls_transaction(SYSTEM_CONTEXT):
        lock_every_account()
        summary.accounts_held = AppUser.objects.filter(recovery_pending=False).update(
            recovery_pending=True, authorization_revision=F("authorization_revision") + 1, updated_at=now
        )
        _audit("restore.hold_accounts", summary)
    return summary

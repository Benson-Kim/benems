"""Server-side sessions: creation, listing, revocation and step-up MFA verification."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable
from datetime import datetime

from django.db.models import QuerySet

from apps.identity.models import AppUser, SessionLimits, UserSession
from apps.identity.services.authorization import has_privileged_role
from apps.identity.services.restore import record_tombstone
from apps.platform.domain.errors import ConflictError, NotFoundError
from apps.platform.models import RestoreTombstone
from apps.platform.services.audit import record_audit_event

SESSION_RECORD_KEY = "_kh_session_record"
# Set on a request whose session the server ends, naming why, so that it is not taken for a sign-out.
SESSION_REFUSAL_ATTR = "session_refusal"
# How recently the session must have passed an MFA check for a step-up-protected action.
STEP_UP_MAX_AGE_SECONDS = 300


def session_key_hash(session_key: str) -> str:
    return hashlib.sha256(session_key.encode("ascii")).hexdigest()


def session_limits(privileged: bool) -> SessionLimits:
    """Privileged: 20 min idle / 8 h absolute. Standard: 1 h idle / 24 h absolute."""
    return UserSession.limits_for(privileged)


def create_user_session(
    user: AppUser,
    session_key: str,
    *,
    now: datetime,
    started_at: datetime | None = None,
    ip_hash: str = "",
    user_agent: str = "",
) -> UserSession:
    return UserSession.open_for(
        user,
        session_key_hash=session_key_hash(session_key),
        privileged=has_privileged_role(user, now),
        started_at=started_at or now,
        now=now,
        ip_hash=ip_hash,
        user_agent=user_agent,
    )


def find_session(session_key: str) -> UserSession | None:
    return UserSession.objects.filter(session_key_hash=session_key_hash(session_key)).first()


def register_session(
    user: AppUser,
    session_key: str,
    *,
    now: datetime,
    replaces: object = None,
    ip_hash: str = "",
    user_agent: str = "",
) -> UserSession:
    """Record the session at sign-in, so revocation and the idle limit apply before its first request.

    ``replaces`` is the record the browser session carried until now; signing in again ends it. A key that
    was ever registered is refused, so a new sign-in can never continue an ended or expired session: the
    caller gives the browser a fresh key first (see session_key_is_taken).
    """
    if session_key_is_taken(session_key):
        raise ConflictError("This session key is already registered.")
    record = create_user_session(user, session_key, now=now, ip_hash=ip_hash, user_agent=user_agent)
    replaced = _record_id(replaces)
    if replaced is not None:
        end_sessions(user, "signed_in_again", now=now, only=replaced)
    return record


def session_key_is_taken(session_key: str) -> bool:
    return UserSession.objects.filter(session_key_hash=session_key_hash(session_key)).exists()


def _record_id(value: object) -> uuid.UUID | None:
    if not isinstance(value, str):
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def resolve_session(
    user: AppUser, session_key: str, record_id: object, *, on_rebind: Callable[[], None]
) -> UserSession | None:
    """The locked record for this session key, or the record this session registered at sign-in when the key
    has since rotated (for example after a password change). None means the session was never registered
    and must be refused. ``on_rebind`` drops the MFA proof the browser session carried under its old key.
    Call inside a transaction."""
    locked = UserSession.objects.select_for_update()
    key_hash = session_key_hash(session_key)
    record = locked.filter(session_key_hash=key_hash).first()
    if record is not None:
        return record
    pk = _record_id(record_id)
    if pk is None:
        return None
    record = locked.filter(pk=pk, user=user, revoked_at__isnull=True).first()
    if record is not None and record.session_key_hash != key_hash:
        record.rebind(key_hash)
        on_rebind()
    return record


def list_active_sessions(user: AppUser, *, now: datetime) -> list[UserSession]:
    candidates = UserSession.objects.filter(user=user, revoked_at__isnull=True).order_by("-last_seen_at")
    return [session for session in candidates if session.expiry_reason(user, now) is None]


def _owned(user: AppUser) -> QuerySet[UserSession]:
    return UserSession.objects.filter(user=user, revoked_at__isnull=True)


def revoke_session(actor: AppUser, session_id: uuid.UUID, *, now: datetime) -> UserSession:
    """Revoke one of the actor's own sessions. Another user's session id is reported as not found."""
    session = _owned(actor).select_for_update().filter(pk=session_id).first()
    if session is None:
        raise NotFoundError("Session not found.")
    session.revoke("user_revoked", now)
    record_tombstone(RestoreTombstone.ControlType.SESSION_REVOKED, session.pk, "user_revoked", now=now)
    record_audit_event(
        action="session.revoke",
        resource_type="session",
        resource_id=str(session.pk),
        outcome="success",
        actor_id=actor.pk,
    )
    return session


def revoke_other_sessions(actor: AppUser, current_session_key: str, *, now: datetime) -> int:
    current = find_session(current_session_key)
    count = end_sessions(actor, "user_revoked_others", now=now, keep=current.pk if current else None)
    record_audit_event(
        action="session.revoke_others",
        resource_type="user",
        resource_id=str(actor.pk),
        outcome="success",
        actor_id=actor.pk,
        metadata={"revoked": count},
    )
    return count


def end_sessions(
    user: AppUser,
    reason: str,
    *,
    now: datetime,
    only: uuid.UUID | None = None,
    keep: uuid.UUID | None = None,
) -> int:
    """Revoke the account's active sessions, or ``only`` one, or all but the one to ``keep``, each with a
    restore tombstone. Writes no audit event; the caller records one when anything ended."""
    sessions = _owned(user).select_for_update().order_by("pk")
    if only is not None:
        sessions = sessions.filter(pk=only)
    if keep is not None:
        sessions = sessions.exclude(pk=keep)
    count = 0
    for session in sessions:
        session.revoke(reason, now)
        record_tombstone(RestoreTombstone.ControlType.SESSION_REVOKED, session.pk, reason, now=now)
        count += 1
    return count


def revoke_all_sessions(user: AppUser, reason: str, *, now: datetime) -> int:
    """Revoke every session of ``user`` as part of a change to the account whose own tombstone covers them.
    Call inside a system transaction: the actor is not the owner."""
    count = 0
    for session in _owned(user).select_for_update().order_by("pk"):
        session.revoke(reason, now)
        count += 1
    return count


def mark_step_up_verified(session: UserSession, verified_at: datetime) -> None:
    session.mfa_verified_at = verified_at
    session.save(update_fields=["mfa_verified_at"])


def step_up_is_fresh(session: UserSession | None, *, now: datetime, max_age_seconds: int) -> bool:
    if session is None or session.mfa_verified_at is None:
        return False
    age = (now - session.mfa_verified_at).total_seconds()
    return 0 <= age <= max_age_seconds

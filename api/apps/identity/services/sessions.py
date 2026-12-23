"""Server-side sessions: creation, listing, revocation and step-up MFA verification."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime

from django.db.models import QuerySet

from apps.identity.models import AppUser, SessionLimits, UserSession
from apps.identity.services.authorization import has_privileged_role
from apps.identity.services.restore import record_tombstone
from apps.platform.domain.errors import NotFoundError
from apps.platform.models import RestoreTombstone
from apps.platform.services.audit import record_audit_event

SESSION_RECORD_KEY = "_kh_session_record"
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
    user: AppUser, session_key: str, *, now: datetime, ip_hash: str = "", user_agent: str = ""
) -> UserSession:
    """Record the session at sign-in, so revocation and the idle limit apply before its first request."""
    existing = find_session(session_key)
    if existing is not None and existing.user_id == user.pk:
        return existing
    return create_user_session(user, session_key, now=now, ip_hash=ip_hash, user_agent=user_agent)


def resolve_session(user: AppUser, session_key: str, record_id: object) -> UserSession | None:
    """The record for this session key, or the record this session registered at sign-in when the key
    has since rotated (for example after a password change). None means the session was never
    registered and must be refused."""
    record = find_session(session_key)
    if record is not None:
        return record
    if not isinstance(record_id, str):
        return None
    try:
        pk = uuid.UUID(record_id)
    except ValueError:
        return None
    record = UserSession.objects.filter(pk=pk, user=user, revoked_at__isnull=True).first()
    if record is not None:
        record.rebind(session_key_hash(session_key))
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
    current = session_key_hash(current_session_key)
    count = 0
    for session in _owned(actor).select_for_update().exclude(session_key_hash=current):
        session.revoke("user_revoked_others", now)
        record_tombstone(RestoreTombstone.ControlType.SESSION_REVOKED, session.pk, "user_revoked_others", now=now)
        count += 1
    record_audit_event(
        action="session.revoke_others",
        resource_type="user",
        resource_id=str(actor.pk),
        outcome="success",
        actor_id=actor.pk,
        metadata={"revoked": count},
    )
    return count


def revoke_all_sessions(user: AppUser, reason: str, *, now: datetime) -> int:
    """Revoke every session of ``user``. Call inside a system transaction: the actor is not the owner."""
    count = 0
    for session in _owned(user).select_for_update():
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

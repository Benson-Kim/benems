"""Trap identifiers: creating them, recognising one in a request, and closing the account that named it."""

from __future__ import annotations

import hashlib
import hmac
import logging
import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta

from django.conf import settings

from apps.detection.models import TrapHit, TrapRecord
from apps.detection.services.read_budget import require_fresh_check
from apps.identity.models import AppUser, UserSession
from apps.identity.services.locking import lock_accounts
from apps.identity.services.restore import accounts_on_hold, record_tombstone
from apps.identity.services.sessions import revoke_all_sessions, session_key_hash
from apps.platform.domain.errors import ConflictError, NotFoundError
from apps.platform.models import RestoreTombstone
from apps.platform.services.audit import record_audit_event
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.ratelimit import check_rate_limit
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.platform.services.sweeps import run_each

logger = logging.getLogger("apps.detection")

ALARM_MESSAGE = "Trap record read"
_DIGEST_PURPOSE = b"benems.trap-record.v1:"
LINK_ALERT_WINDOW_SECONDS = 3600
# A link can fool someone once, and their browser may follow it more than once in that session. Coming back to
# a trap in a new session, or reaching a second one, in this time is no accident.
LINKS_REMEMBERED = timedelta(days=30)


def _digest(secret: str | bytes, identifier: uuid.UUID) -> str:
    key = secret.encode("utf-8") if isinstance(secret, str) else secret
    return hmac.new(key, _DIGEST_PURPOSE + identifier.bytes, hashlib.sha256).hexdigest()


def _keys() -> list[str | bytes]:
    return [settings.SECRET_KEY, *settings.SECRET_KEY_FALLBACKS]


def create_trap(placement: str, *, now: datetime) -> tuple[TrapRecord, uuid.UUID]:
    """Returns the identifier once; it cannot be recovered afterwards."""
    identifier = uuid.uuid4()
    with rls_transaction(SYSTEM_CONTEXT):
        trap = TrapRecord.objects.create(
            digest=_digest(settings.SECRET_KEY, identifier), placement=placement, created_at=now
        )
        record_audit_event(
            action="detection.trap_created", resource_type="trap", resource_id=str(trap.pk), outcome="success"
        )
    return trap, identifier


def retire_trap(trap_id: uuid.UUID, *, now: datetime) -> TrapRecord:
    """For a trap whose identifier has become known: from here on naming it has no effect."""
    with rls_transaction(SYSTEM_CONTEXT):
        trap = TrapRecord.objects.select_for_update().filter(pk=trap_id).first()
        if trap is None:
            raise NotFoundError("Trap not found.")
        if trap.retired_at is not None:
            raise ConflictError("This trap is already retired.")
        trap.retired_at = now
        trap.save(update_fields=["retired_at"])
        record_audit_event(
            action="detection.trap_retired", resource_type="trap", resource_id=str(trap.pk), outcome="success"
        )
    return trap


def find_trap(identifiers: Iterable[uuid.UUID]) -> TrapRecord | None:
    digests = [_digest(key, identifier) for key in _keys() for identifier in identifiers]
    if not digests:
        return None
    with rls_transaction(SYSTEM_CONTEXT):
        return (
            TrapRecord.objects.filter(digest__in=digests, retired_at__isnull=True).order_by("created_at", "id").first()
        )


def record_hit(
    trap: TrapRecord, user_id: uuid.UUID, session_key: str, *, linked: bool, now: datetime, request_id: str
) -> TrapHit:
    """Store the hit without touching the account row, which the person's own requests may hold locked."""
    response = TrapHit.Response.END_SESSION if linked else TrapHit.Response.HOLD_ACCOUNT
    with rls_transaction(SYSTEM_CONTEXT):
        return TrapHit.objects.create(
            trap=trap,
            user_id=user_id,
            session_key_hash=session_key_hash(session_key),
            response=response,
            request_id=request_id,
            occurred_at=now,
        )


def open_hits(user_id: uuid.UUID) -> list[uuid.UUID]:
    with rls_transaction(SYSTEM_CONTEXT):
        hits = TrapHit.objects.filter(user_id=user_id, handled_at__isnull=True).order_by("occurred_at", "id")
        return list(hits.values_list("pk", flat=True))


def _hold_account(user: AppUser, now: datetime) -> tuple[str, int]:
    """Close the account until two custodians release it.

    An account that a restore closed is held as well: without that it would be released with all the others,
    and nobody would look into it."""
    if user.pk not in accounts_on_hold():
        user.recovery_pending = True
        user.save(update_fields=["recovery_pending", "updated_at"])
        user.bump_authorization_revision()
        record_tombstone(RestoreTombstone.ControlType.ACCOUNT_HELD, user.pk, "Trap record read", now=now)
    return "detection.trap_triggered", revoke_all_sessions(user, "detection_hold", now=now)


def _end_session(user: AppUser, hit: TrapHit, now: datetime) -> tuple[str, int]:
    """A link on another site can send an innocent person's browser here, so the account stays open.

    A program can pretend to be such a link, so reading on takes a new sign-in and identity check."""
    session = (
        UserSession.objects.select_for_update()
        .filter(user=user, session_key_hash=hit.session_key_hash, revoked_at__isnull=True)
        .first()
    )
    if session is not None:
        session.revoke("detection_link", now)
        record_tombstone(RestoreTombstone.ControlType.SESSION_REVOKED, session.pk, "Trap record linked", now=now)
    require_fresh_check(user.pk, now)
    return "detection.trap_linked", int(session is not None)


def _came_back(hit: TrapHit) -> bool:
    earlier = TrapHit.objects.filter(
        user_id=hit.user_id,
        response=TrapHit.Response.END_SESSION,
        occurred_at__gt=hit.occurred_at - LINKS_REMEMBERED,
        occurred_at__lte=hit.occurred_at,
    )
    return earlier.exclude(trap_id=hit.trap_id, session_key_hash=hit.session_key_hash).exists()


def handle_hit(hit_id: uuid.UUID, *, now: datetime) -> bool:
    """Carry out the stored response once. False when it was already done."""
    with rls_transaction(SYSTEM_CONTEXT):
        user_id = TrapHit.objects.values_list("user_id", flat=True).get(pk=hit_id)
        # Account before hit: every path that closes an account locks it first.
        user = lock_accounts(user_id).get(user_id)
        hit = TrapHit.objects.select_for_update().get(pk=hit_id)
        if hit.handled_at is not None:
            return False
        if hit.response == TrapHit.Response.END_SESSION and _came_back(hit):
            hit.response = TrapHit.Response.HOLD_ACCOUNT
        hit.handled_at = now
        hit.save(update_fields=["response", "handled_at"])
        if user is None:
            return False
        held = hit.response == TrapHit.Response.HOLD_ACCOUNT
        # Every hit is audited and logged, but asking again and again must not bury the first alert in others.
        alert = (
            user.pk not in accounts_on_hold()
            if held
            else check_rate_limit(f"trap-link:{user.pk}", 1, LINK_ALERT_WINDOW_SECONDS)
        )
        event, revoked = _hold_account(user, now) if held else _end_session(user, hit, now)
        facts = {"user_id": str(user.pk), "trap_id": str(hit.trap_id), "occurred_at": hit.occurred_at.isoformat()}
        if alert:
            enqueue_outbox_event(event, {"priority": "high", **facts})
        record_audit_event(
            action=event,
            resource_type="user",
            resource_id=str(user.pk),
            outcome="denied",
            actor_id=user.pk,
            request_id=hit.request_id,
            metadata={"trap_id": str(hit.trap_id), "sessions_revoked": revoked},
        )
    # The infrastructure raises an alarm on this message.
    logger.warning(ALARM_MESSAGE, extra={"hit_id": str(hit_id), "event": event})
    return True


def handle_open_hits(*, now: datetime) -> tuple[int, int]:
    """Finish every hit a stopped worker left open: how many were handled, and how many failed."""
    with rls_transaction(SYSTEM_CONTEXT):
        hits = list(
            TrapHit.objects.filter(handled_at__isnull=True).order_by("occurred_at", "id").values_list("pk", flat=True)
        )
    handled, failed = run_each(hits, lambda hit_id: handle_hit(hit_id, now=now))
    return sum(handled), failed

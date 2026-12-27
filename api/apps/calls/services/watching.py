"""The watch over open calls. It compares the records with who is really connected, so a message that was lost, a
removal that failed or a media server that fell silent is put right within seconds.

Several watches can run at once: each call is held while it is changed, and what is sent twice does no harm.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from django.db import DatabaseError, close_old_connections
from django.utils import timezone

from apps.calls.domain import call_rules as rules
from apps.calls.domain.call_rules import CallState, EndedReason, ParticipantState
from apps.calls.models import CallParticipant, CallSession
from apps.calls.services import media_server as media
from apps.calls.services.access import lock_call
from apps.calls.services.enforcement import follow, note_closed
from apps.calls.services.media_server import MediaServerError, Present
from apps.calls.services.recording import stop_unless_agreed
from apps.calls.services.safeguarding import is_watched_over
from apps.calls.services.settling import end_call, settle, settle_call
from apps.calls.services.webhooks import note_presence
from apps.identity.models import RoleGrant
from apps.messaging.services.chat.signals import announce_rooms
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

logger = logging.getLogger(__name__)
TICK_SECONDS = 1.0
ROUND_SECONDS = 10.0
UNREACHABLE_CHECKS = 2
# News of a connection and a list of connections can cross on the way.
CROSSING = timedelta(seconds=5)
_AT_ONCE = 8
_CLOSED_AT_ONCE = 24


def end_overdue_pauses(now: datetime) -> int:
    with rls_transaction(SYSTEM_CONTEXT):
        due = CallSession.objects.filter(state=CallState.PAUSED.value, safeguarding_grace_deadline_at__lte=now)
        call_ids = list(due.values_list("pk", flat=True))
    for call_id in call_ids:
        settle(call_id, now)
    return len(call_ids)


def settle_expired_access(since: datetime, now: datetime) -> int:
    """Nothing announces that access has run out, so this looks for it."""
    with rls_transaction(SYSTEM_CONTEXT):
        expired = RoleGrant.objects.filter(valid_until__gt=since, valid_until__lte=now)
        open_calls = CallSession.objects.filter(state__in=[state.value for state in rules.ACTIVE_STATES])
        affected = open_calls.filter(participants__user__in=expired.values("user")).distinct()
        call_ids = list(affected.values_list("pk", flat=True))
    for call_id in call_ids:
        settle(call_id, now)
    return len(call_ids)


def _close_one(call_id: uuid.UUID, room: str) -> uuid.UUID | None:
    try:
        media.media_server().delete_room(room)
    except MediaServerError:
        return None
    return call_id


def close_left_rooms() -> int:
    """Rooms of ended calls that the media server has not confirmed closing. Each is asked for once a round."""
    with rls_transaction(SYSTEM_CONTEXT):
        left = CallSession.objects.filter(state=CallState.ENDED.value, room_closed_at__isnull=True)
        rooms = list(left.order_by("-ended_at").values_list("pk", "livekit_room_name")[:_CLOSED_AT_ONCE])
    if not rooms:
        return 0
    with ThreadPoolExecutor(max_workers=min(_AT_ONCE, len(rooms))) as pool:
        closed = [call_id for call_id in pool.map(_close_one, *zip(*rooms, strict=True)) if call_id is not None]
    for call_id in closed:
        note_closed(call_id)
    if len(closed) < len(rooms):
        logger.error("Rooms of ended calls are still open", extra={"event": "call_rooms_left_open"})
    return len(closed)


def _present(room: str) -> list[Present] | None:
    try:
        return media.media_server().present(room)
    except MediaServerError:
        return None


def check_calls(now: datetime) -> int:
    """One round over every open call."""
    with rls_transaction(SYSTEM_CONTEXT):
        open_calls = CallSession.objects.filter(state__in=[state.value for state in rules.ACTIVE_STATES])
        rooms = dict(open_calls.order_by("created_at").values_list("pk", "livekit_room_name"))
    if not rooms:
        return 0
    with ThreadPoolExecutor(max_workers=min(_AT_ONCE, len(rooms))) as pool:
        found = list(pool.map(_present, rooms.values()))
    for call_id, present in zip(rooms, found, strict=True):
        try:
            _check(call_id, present, now)
        except DatabaseError:
            raise
        except Exception:
            logger.exception("A call could not be checked", extra={"event": "call_check_failed"})
    return len(rooms)


def _check(call_id: uuid.UUID, present: Sequence[Present] | None, now: datetime) -> None:
    if present is None:
        _note_silence(call_id, now)
        return
    with rls_transaction(SYSTEM_CONTEXT):
        call = lock_call(call_id)
        if call is None or not call.is_active:
            return
        before = call.version
        if call.unreachable_checks:
            call.unreachable_checks = 0
            call.save_change("unreachable_checks")
        _match(call, present, now)
        note_presence(call, now)
        cut_off = settle_call(call, now)
        if call.is_active:
            stop_unless_agreed(call, now)
            _end_if_deserted(call, now)
        if call.version != before:
            announce_rooms([call.chat_room_id])
    follow(call_id, cut_off, present)


def _just_connected(person: CallParticipant, now: datetime) -> bool:
    return person.connected_at is not None and person.connected_at > now - CROSSING


def _match(call: CallSession, present: Sequence[Present], now: datetime) -> None:
    connections = {one.identity: one.sid for one in present}
    people: list[CallParticipant] = [person for person in call.participants.all() if person.is_inside]
    for person in people:
        sid = connections.get(person.identity)
        if sid is not None and (person.state != ParticipantState.CONNECTED or person.media_session != sid):
            person.connect(sid, now)
        elif sid is None and person.state == ParticipantState.CONNECTED and not _just_connected(person, now):
            person.leave(ParticipantState.LEFT, now)


def _end_if_deserted(call: CallSession, now: datetime) -> None:
    if call.empty_since is None:
        return
    is_ringing = call.state == CallState.RINGING
    if now - call.empty_since >= (rules.UNANSWERED if is_ringing else rules.EMPTY):
        end_call(call, EndedReason.NOT_ANSWERED if is_ringing else EndedReason.EVERYONE_LEFT, now)


def _note_silence(call_id: uuid.UUID, now: datetime) -> None:
    """Nobody can tell who is in a call that the media server says nothing about, so one with a minor ends."""
    with rls_transaction(SYSTEM_CONTEXT):
        call = lock_call(call_id)
        if call is None or not call.is_active:
            return
        call.unreachable_checks = min(call.unreachable_checks + 1, 1000)
        call.save_change("unreachable_checks")
        logger.warning("The media server did not answer", extra={"event": "media_server_unreachable"})
        if is_watched_over(call) and call.unreachable_checks >= UNREACHABLE_CHECKS:
            end_call(call, EndedReason.MEDIA_UNREACHABLE, now)


def watch_until(stop: threading.Event) -> None:
    next_round = 0.0
    looked_at = timezone.now()
    while not stop.is_set():
        close_old_connections()
        started = time.monotonic()
        try:
            now = timezone.now()
            end_overdue_pauses(now)
            settle_expired_access(looked_at, now)
            looked_at = now
            if started >= next_round and media.is_set_up():
                next_round = started + ROUND_SECONDS
                check_calls(timezone.now())
                close_left_rooms()
        except DatabaseError:
            logger.exception("The watch over calls lost the database", extra={"event": "call_watch_database_error"})
        stop.wait(max(0.0, TICK_SECONDS - (time.monotonic() - started)))

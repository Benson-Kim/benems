"""The watch over open calls. It compares the records with who is really connected, so a message that was lost, a
removal that failed or a media server that fell silent is put right within seconds.

Several watches can run at once: each call is held while it is changed, and what is sent twice does no harm.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from django.db import close_old_connections, connection
from django.utils import timezone

from apps.calls.domain import call_rules as rules
from apps.calls.domain.call_rules import CallState, EndedReason, ParticipantState
from apps.calls.models import CallParticipant, CallSession
from apps.calls.services import media_server as media
from apps.calls.services.access import is_sensitive, lock_call
from apps.calls.services.enforcement import close_rooms, follow, note_closed
from apps.calls.services.media_server import MediaServerError, Present
from apps.calls.services.recording import start_if_agreed, stop_unless_agreed
from apps.calls.services.settling import apart, end_call, settle, settle_call
from apps.calls.services.webhooks import note_presence
from apps.identity.models import RoleGrant
from apps.messaging.services.chat.signals import announce_rooms
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

logger = logging.getLogger(__name__)
TICK_SECONDS = 1.0
ROUND_SECONDS = 10.0
UNREACHABLE_CHECKS = 2
REPORT_SECONDS = 60.0
# Longer than one pass may take before the watch no longer says that it is well.
_STUCK_SECONDS = 30.0
# News of a connection and a list of connections can cross on the way.
CROSSING = timedelta(seconds=5)
_AT_ONCE = 8
_CLOSED_AT_ONCE = 24


def _settle_each(call_ids: Sequence[uuid.UUID], now: datetime) -> int:
    for call_id in call_ids:
        with apart():
            settle(call_id, now)
    return len(call_ids)


def _end_if_overdue(call_id: uuid.UUID, now: datetime) -> bool:
    with rls_transaction(SYSTEM_CONTEXT):
        call = lock_call(call_id)
        deadline = call.safeguarding_grace_deadline_at if call is not None else None
        if call is None or call.state != CallState.PAUSED or deadline is None or deadline > now:
            return False
        end_call(call, EndedReason.CHAPERONE_MINIMUM_LOST, now, closes_room=False)
    return True


def end_overdue_pauses(now: datetime) -> int:
    """All of them end before the media server is asked to close the first room."""
    with rls_transaction(SYSTEM_CONTEXT):
        due = CallSession.objects.filter(state=CallState.PAUSED.value, safeguarding_grace_deadline_at__lte=now)
        call_ids = list(due.order_by("safeguarding_grace_deadline_at").values_list("pk", flat=True))
    ended: list[uuid.UUID] = []
    for call_id in call_ids:
        with apart():
            if _end_if_overdue(call_id, now):
                ended.append(call_id)
    close_rooms(ended)
    return len(ended)


def settle_expired_access(since: datetime, now: datetime) -> int:
    """Nothing announces that access has run out, so this looks for it."""
    with rls_transaction(SYSTEM_CONTEXT):
        expired = RoleGrant.objects.filter(valid_until__gt=since, valid_until__lte=now)
        open_calls = CallSession.objects.filter(state__in=[state.value for state in rules.ACTIVE_STATES])
        affected = open_calls.filter(participants__user__in=expired.values("user")).distinct()
        call_ids = list(affected.values_list("pk", flat=True))
    return _settle_each(call_ids, now)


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
        rooms = list(left.order_by("-ended_at").values_list("pk", "media_room_name")[:_CLOSED_AT_ONCE])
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
    started = time.monotonic()
    with rls_transaction(SYSTEM_CONTEXT):
        open_calls = CallSession.objects.filter(state__in=[state.value for state in rules.ACTIVE_STATES])
        rooms = dict(open_calls.order_by("created_at").values_list("pk", "media_room_name"))
    if not rooms:
        return 0
    with ThreadPoolExecutor(max_workers=min(_AT_ONCE, len(rooms))) as pool:
        found = dict(zip(rooms, pool.map(_present, rooms.values()), strict=True))
    lost: list[uuid.UUID] = []
    for call_id in (call_id for call_id, present in found.items() if present is None):
        with apart():
            if _note_silence(call_id, now + timedelta(seconds=time.monotonic() - started)):
                lost.append(call_id)
    for call_id, present in found.items():
        if present is None:
            continue
        # The calls before this one can have taken a while, and the list is as old as it was
        with apart():
            _check(call_id, present, now, now + timedelta(seconds=time.monotonic() - started))
    # A server that is down makes each of these wait, and the calls on the others must not
    with apart():
        close_rooms(lost)
    return len(rooms)


def _check(call_id: uuid.UUID, present: Sequence[Present], asked_at: datetime, now: datetime) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        call = lock_call(call_id)
        if call is None or not call.is_active:
            return
        before = call.version
        if call.unreachable_checks:
            call.unreachable_checks = 0
            call.save_change("unreachable_checks")
        _match(call, present, asked_at, now)
        note_presence(call, now)
        cut_off = settle_call(call, now)
        if call.is_active:
            stop_unless_agreed(call, now)
            start_if_agreed(call)
            _end_if_deserted(call, now)
        if call.version != before:
            announce_rooms([call.chat_room_id])
    follow(call_id, cut_off, present)


def _just_connected(person: CallParticipant, asked_at: datetime) -> bool:
    return person.connected_at is not None and person.connected_at > asked_at - CROSSING


def _match(call: CallSession, present: Sequence[Present], asked_at: datetime, now: datetime) -> None:
    connections = {one.identity: one.sid for one in present}
    people: list[CallParticipant] = [person for person in call.participants.all() if person.is_inside]
    for person in people:
        sid = connections.get(person.identity)
        if sid is not None and sid == person.ended_media_session:
            continue
        is_known = person.state == ParticipantState.CONNECTED
        # What is known of them is newer than the list
        if is_known and _just_connected(person, asked_at):
            continue
        if sid is not None:
            if not is_known or person.media_session != sid:
                person.connect(sid, now)
        elif is_known or person.is_expected_back:
            person.lose_connection(now)


def _end_if_deserted(call: CallSession, now: datetime) -> None:
    if call.empty_since is None:
        return
    is_ringing = call.state == CallState.RINGING
    if now - call.empty_since >= (rules.UNANSWERED if is_ringing else rules.EMPTY):
        end_call(call, EndedReason.NOT_ANSWERED if is_ringing else EndedReason.EVERYONE_LEFT, now)


def _note_silence(call_id: uuid.UUID, now: datetime) -> bool:
    """Nobody can tell who is in a call that the media server says nothing about, so one that must not go
    on with the wrong person in it ends. True when it did, and its room is still to be closed."""
    with rls_transaction(SYSTEM_CONTEXT):
        call = lock_call(call_id)
        if call is None or not call.is_active:
            return False
        call.unreachable_checks = min(call.unreachable_checks + 1, 1000)
        call.save_change("unreachable_checks")
        logger.warning("The media server did not answer", extra={"event": "media_server_unreachable"})
        if not is_sensitive(call) or call.unreachable_checks < UNREACHABLE_CHECKS:
            return False
        end_call(call, EndedReason.MEDIA_UNREACHABLE, now, closes_room=False)
    return True


def _repeat(stop: threading.Event, every: float, work: Callable[[], None]) -> None:
    """Until told to stop. A pass that fails is reported and the next one comes all the same."""
    while not stop.is_set():
        started = time.monotonic()
        try:
            close_old_connections()
            work()
        except Exception:
            logger.exception("The watch over calls failed", extra={"event": "call_watch_failed"})
        stop.wait(max(0.0, every - (time.monotonic() - started)))
    connection.close()


class _Watch:
    """Two passes that never wait for each other: one ends pauses in time, the other compares calls with the media
    server. The first asks it only to close the rooms of calls that are over already, or to follow an access that ran
    out."""

    def __init__(self) -> None:
        self._looked_at = timezone.now()
        self._in_time = time.monotonic()
        self._reported = float("-inf")

    def keep_time(self) -> None:
        now = timezone.now()
        end_overdue_pauses(now)
        settle_expired_access(self._looked_at, now)
        self._looked_at = now
        self._in_time = time.monotonic()

    def check(self) -> None:
        if media.is_set_up():
            check_calls(timezone.now())
            close_left_rooms()
        now = time.monotonic()
        if now - self._in_time < _STUCK_SECONDS and now - self._reported >= REPORT_SECONDS - ROUND_SECONDS / 2:
            self._reported = now
            logger.info("Calls are watched over", extra={"event": "call_watch_alive"})


def watch_until(stop: threading.Event) -> None:
    watch = _Watch()
    keeper = threading.Thread(target=_repeat, args=(stop, TICK_SECONDS, watch.keep_time), name="call-deadlines")
    keeper.start()
    _repeat(stop, ROUND_SECONDS, watch.check)
    keeper.join()

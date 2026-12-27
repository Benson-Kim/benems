"""Makes the media server follow what the records say.

Everything here is worked out from the records when it is sent, so sending it again, late or twice does no harm. What
cannot be sent is sent again by the watch over calls.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.calls.domain import call_rules as rules
from apps.calls.domain.call_rules import CallState, EndedReason
from apps.calls.models import CallParticipant, CallSession
from apps.calls.services import media_server as media
from apps.calls.services.access import is_sensitive, lock_call
from apps.calls.services.media_server import NOTHING, MediaServerError, NotThereError, Permission, Present
from apps.messaging.services.chat.signals import announce_rooms
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

logger = logging.getLogger(__name__)
_AT_ONCE = 8
# A call that changes more often than this has others who follow it too.
_ROUNDS = 5

MICROPHONE = "microphone"
CAMERA = "camera"
SCREEN = ("screen_share", "screen_share_audio")


@dataclass(frozen=True, slots=True)
class Picture:
    """What the media server should show of one call."""

    call_id: uuid.UUID
    room: str
    state: CallState
    metadata: str
    is_sensitive: bool
    allowed: dict[str, Permission]
    recording_job: str


def permission_for(call: CallSession, person: CallParticipant) -> Permission:
    if call.state == CallState.PAUSED:
        return NOTHING
    leads = person.role in rules.MODERATORS
    if call.stage_mode and not person.is_on_stage and person.role not in rules.ALWAYS_ON_STAGE:
        return Permission(can_publish=False, can_subscribe=True)
    sources: list[str] = [] if person.is_muted_by_host else [MICROPHONE]
    if not settings.CALLS_TURN_AUDIO_ONLY:
        sources += [CAMERA] if call.camera_allowed or leads else []
        sources += SCREEN if call.screen_share_allowed or leads else []
    return Permission(can_publish=bool(sources), can_subscribe=True, sources=tuple(sorted(sources)))


def metadata_of(call: CallSession) -> str:
    """Everyone in the call sees this, and only the server writes it. ``version`` tells which of two is the later."""
    return json.dumps(
        {
            "version": call.version,
            "state": call.state,
            "required_min_mls_epoch": call.required_min_mls_epoch,
            "stage_mode": call.stage_mode,
        },
        separators=(",", ":"),
    )


def picture_of(call: CallSession) -> Picture:
    """Call with system rights."""
    inside = [person for person in call.participants.all() if person.is_inside]
    return Picture(
        call_id=call.pk,
        room=call.livekit_room_name,
        state=CallState(call.state),
        metadata=metadata_of(call),
        is_sensitive=is_sensitive(call),
        allowed={person.identity: permission_for(call, person) for person in inside},
        recording_job=call.recording_job_id,
    )


def _insist(what: Callable[[], object]) -> bool:
    for attempt in range(media.TRIES):
        if attempt:
            time.sleep(media.RETRY_SECONDS)
        try:
            what()
        except NotThereError:
            return True
        except MediaServerError:
            continue
        return True
    logger.error("The media server did not follow", extra={"event": "media_server_silent"})
    return False


def _all_at_once(jobs: Sequence[Callable[[], object]]) -> list[bool]:
    """None waits for another, so a request that hangs never delays the one that stops people from sending."""
    if not jobs:
        return []
    with ThreadPoolExecutor(max_workers=min(_AT_ONCE, len(jobs))) as pool:
        return list(pool.map(_insist, jobs))


def _who_is_there(room: str) -> Sequence[Present] | None:
    """None when the media server does not say, which is not the same as nobody."""
    found: list[Present] = []
    return found if _insist(lambda: found.extend(media.media_server().present(room))) else None


def _is_silent(picture: Picture) -> bool:
    """Somebody who hangs up can no longer be muted, which looks like a refusal. Asked once, since people may be
    heard meanwhile."""
    try:
        there = media.media_server().present(picture.room)
    except MediaServerError:
        return False
    return all(
        one.identity in picture.allowed and NOTHING.matches(one.permission) and all(track.muted for track in one.tracks)
        for one in there
    )


def _bring_into_line(picture: Picture, cut_off: Iterable[str], present: Sequence[Present] | None) -> bool:
    """False when someone may still be there, or be heard in a paused call, who must not be."""
    server = media.media_server()
    first = [
        partial(server.set_metadata, picture.room, picture.metadata),
        *(partial(server.remove, picture.room, identity) for identity in cut_off),
    ]
    are_out = all(_all_at_once(first)[1:])
    is_paused = picture.state == CallState.PAUSED
    # Somebody who connected after an earlier look must not be heard in a paused call either
    there = _who_is_there(picture.room) if present is None or is_paused else present
    if there is None:
        return are_out and not is_paused
    removals: list[Callable[[], object]] = []
    silencing: list[Callable[[], object]] = []
    giving: list[Callable[[], object]] = []
    for person in there:
        wanted = picture.allowed.get(person.identity)
        if wanted is None:
            removals.append(partial(server.remove, picture.room, person.identity))
            continue
        permit = partial(server.permit, picture.room, person.identity, wanted)
        if wanted.can_publish:
            giving += [] if wanted.matches(person.permission) else [permit]
            continue
        silencing += [
            partial(server.mute, picture.room, person.identity, track.sid) for track in person.tracks if not track.muted
        ]
        silencing += [] if wanted.matches(person.permission) else [permit]
    done = _all_at_once([*removals, *silencing])
    # Asking who is there takes a while, and the call can have been paused since.
    if giving and _picture_now(picture.call_id) == picture:
        _all_at_once(giving)
    if is_paused:
        return are_out and (all(done) or _is_silent(picture))
    return are_out and all(done[: len(removals)])


def _shut(room: str, recording_job: str) -> bool:
    server = media.media_server()
    if recording_job:
        _insist(partial(server.stop_recording, recording_job))
    return _insist(partial(server.delete_room, room))


def _close(picture: Picture) -> None:
    if _shut(picture.room, picture.recording_job):
        note_closed(picture.call_id)


def close_rooms(call_ids: Sequence[uuid.UUID]) -> None:
    """Of calls that have ended, side by side. Call outside any transaction."""
    if not call_ids or not media.is_set_up():
        return
    with rls_transaction(SYSTEM_CONTEXT):
        ended = CallSession.objects.filter(pk__in=call_ids, state=CallState.ENDED.value)
        rooms = list(ended.values_list("pk", "livekit_room_name", "recording_job_id"))
    if not rooms:
        return
    with ThreadPoolExecutor(max_workers=min(_AT_ONCE, len(rooms))) as pool:
        are_shut = list(pool.map(lambda one: _shut(one[1], one[2]), rooms))
    for (call_id, _, _), is_shut in zip(rooms, are_shut, strict=True):
        if is_shut:
            note_closed(call_id)


def note_closed(call_id: uuid.UUID) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        CallSession.objects.filter(pk=call_id, state=CallState.ENDED.value, room_closed_at__isnull=True).update(
            room_closed_at=timezone.now()
        )


def _picture_now(call_id: uuid.UUID) -> Picture:
    with rls_transaction(SYSTEM_CONTEXT):
        return picture_of(CallSession.objects.select_related("chat_room").get(pk=call_id))


def follow(call_id: uuid.UUID, cut_off: Sequence[str] = (), present: Sequence[Present] | None = None) -> None:
    """Call outside any transaction. ``cut_off`` names devices to remove first, without asking who is there.

    What was sent for a call that changed on the way may have undone what someone else sent, so it starts again."""
    if not media.is_set_up():
        return
    picture = _picture_now(call_id)
    is_done = True
    for _ in range(_ROUNDS):
        if picture.state == CallState.ENDED:
            _close(picture)
            return
        is_done = _bring_into_line(picture, cut_off, present)
        before, picture = picture, _picture_now(call_id)
        if picture == before:
            break
        cut_off, present = [identity for identity in cut_off if identity not in picture.allowed], None
    if not is_done and picture.is_sensitive:
        _give_up(picture)


def _give_up(picture: Picture) -> None:
    from apps.calls.services.settling import end_call

    is_paused = picture.state == CallState.PAUSED
    now = timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        call = lock_call(picture.call_id)
        if call is not None and call.is_active:
            reason = EndedReason.MEDIA_UNREACHABLE if is_paused else EndedReason.REMOVAL_FAILED
            end_call(call, reason, now, closes_room=False)
    _close(picture)


def follow_after_commit(call: CallSession, cut_off: Sequence[str] = ()) -> None:
    transaction.on_commit(partial(follow, call.pk, tuple(cut_off)), robust=True)
    announce_rooms([call.chat_room_id])

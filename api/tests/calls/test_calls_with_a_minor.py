"""Two vetted adults watch over every call with someone under eighteen."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from django.utils import timezone

from apps.calls.domain.call_rules import CallState, EndedReason, MeetingKind, ParticipantState
from apps.calls.domain.errors import NotAdmittedError
from apps.calls.services import moderation, settling, watching
from apps.calls.services.access import lock_call
from apps.calls.services.media_server import NOTHING
from apps.identity.models import AppUser
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.calls.support import FakeMediaServer, Held, committed, protected_call, tell
from tests.chat.support import Device, end_access

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.security_authz,
    pytest.mark.usefixtures("application_role", "one_transaction_for_several"),
]
Pair = tuple[AppUser, AppUser]


def _at(moment: datetime, call: Held) -> None:
    with committed():
        settling.settle(call.id, moment)


def test_the_minor_waits_until_two_adults_are_there(media: FakeMediaServer, pair: Pair) -> None:
    held = protected_call(media, pair)
    call, (first, second), young = held.call, held.adults, held.young
    assert call.row().kind == MeetingKind.SAFEGUARDED_MINOR
    call.connect(first)
    waiting = call.join(young)
    assert waiting.me is not None
    assert waiting.me.state == ParticipantState.WAITING_FOR_SUPERVISORS
    with pytest.raises(NotAdmittedError):
        call.token(young)
    assert call.row().state == CallState.RINGING
    call.connect(second)
    assert call.row().state == CallState.LIVE
    assert call.person(young).state == ParticipantState.ADMITTED
    call.connect(young)


def _live(media: FakeMediaServer, pair: Pair, adults: int = 2) -> tuple[Held, list[Device], Device]:
    held = protected_call(media, pair, adults)
    held.call.connect(*held.adults, held.young)
    assert held.call.row().state == CallState.LIVE
    return held.call, list(held.adults), held.young


def test_when_one_adult_drops_nobody_hears_or_sees_anybody(media: FakeMediaServer, pair: Pair) -> None:
    call, (first, second), young = _live(media, pair)
    call.drop(second)
    row = call.row()
    assert (row.state, row.safeguarding_pause_count) == (CallState.PAUSED, 1)
    present = media.rooms[call.room]
    assert set(present) == {f"{one.user.pk}:{one.id}" for one in (first, young)}
    assert all(track.muted for one in present.values() for track in one.tracks)
    assert all(one.permission == NOTHING for one in present.values())
    with pytest.raises(NotAdmittedError, match="two vetted adults"):
        call.token(young)

    call.connect(second)
    row = call.row()
    assert (row.state, row.safeguarding_grace_deadline_at) == (CallState.LIVE, None)
    assert all(one.permission != NOTHING for one in media.rooms[call.room].values() if one.permission)


def test_a_third_adult_keeps_the_call_going(media: FakeMediaServer, pair: Pair) -> None:
    call, (_, second, third), _ = _live(media, pair, adults=3)
    call.drop(second)
    assert call.row().state == CallState.LIVE
    call.drop(third)
    assert call.row().state == CallState.PAUSED


def test_the_third_drop_ends_the_call(media: FakeMediaServer, pair: Pair) -> None:
    call, (_, second), _ = _live(media, pair)
    for count in (1, 2):
        call.drop(second)
        assert call.row().safeguarding_pause_count == count
        call.connect(second)
    call.drop(second)
    row = call.row()
    assert (row.state, row.ended_reason) == (CallState.ENDED, EndedReason.CHAPERONE_MINIMUM_LOST)
    assert row.safeguarding_pause_count == 2
    assert call.room not in media.rooms


def test_pauses_last_twenty_seconds_together(media: FakeMediaServer, pair: Pair) -> None:
    call, (_, second), _ = _live(media, pair)
    call.drop(second)
    first_deadline = call.row().safeguarding_grace_deadline_at
    assert first_deadline is not None
    with rls_transaction(SYSTEM_CONTEXT):
        # The second adult is back after fifteen of the twenty seconds.
        held = lock_call(call.id)
        assert held is not None
        media_id = media.connect(call.room, f"{second.user.pk}:{second.id}")
        person = held.participants.get(user=second.user)
        person.let_in(timezone.now())
        person.connect(media_id.sid, timezone.now())
        settling.settle_call(held, first_deadline - timedelta(seconds=5))
    row = call.row()
    assert (row.state, row.safeguarding_pause_total_seconds) == (CallState.LIVE, 15)

    before = timezone.now()
    call.drop(second)
    deadline = call.row().safeguarding_grace_deadline_at
    assert deadline is not None
    assert timedelta(seconds=4) <= deadline - before <= timedelta(seconds=6)
    with committed():
        watching.end_overdue_pauses(deadline)
    row = call.row()
    assert (row.ended_reason, row.safeguarding_pause_total_seconds) == (EndedReason.CHAPERONE_MINIMUM_LOST, 20)


def test_an_adult_who_loses_their_clearance_no_longer_counts(media: FakeMediaServer, pair: Pair) -> None:
    call, (_, second), _ = _live(media, pair)
    end_access(second.user)
    _at(timezone.now(), call)
    assert call.row().state == CallState.PAUSED
    assert call.person(second).state == ParticipantState.EVICTED


def test_the_watch_notices_what_no_message_told(media: FakeMediaServer, pair: Pair) -> None:
    call, (_, second), _ = _live(media, pair)
    media.rooms[call.room].pop(f"{second.user.pk}:{second.id}")
    now = timezone.now() + timedelta(seconds=10)
    watching.check_calls(now)
    assert call.row().state == CallState.PAUSED
    assert all(track.muted for one in media.rooms[call.room].values() for track in one.tracks)
    watching.end_overdue_pauses(now + timedelta(seconds=20))
    assert call.row().ended_reason == EndedReason.CHAPERONE_MINIMUM_LOST


def test_the_call_ends_when_the_media_server_is_silent_twice(media: FakeMediaServer, pair: Pair) -> None:
    call, _, _ = _live(media, pair)
    media.broken = {"present"}
    watching.check_calls(timezone.now())
    assert call.row().state == CallState.LIVE
    with committed():
        watching.check_calls(timezone.now())
    assert call.row().ended_reason == EndedReason.MEDIA_UNREACHABLE
    assert media.times("delete_room") == 1


def test_a_room_that_could_not_be_closed_is_closed_as_soon_as_it_can_be(media: FakeMediaServer, pair: Pair) -> None:
    call, _, _ = _live(media, pair)
    media.broken = {"everything"}
    for _ in range(2):
        with committed():
            watching.check_calls(timezone.now())
    assert (call.row().ended_reason, call.row().room_closed_at) == (EndedReason.MEDIA_UNREACHABLE, None)
    assert watching.close_left_rooms() == 0
    media.broken = set()
    assert watching.close_left_rooms() == 1
    assert call.room not in media.rooms
    assert call.row().room_closed_at is not None
    assert watching.close_left_rooms() == 0


def test_someone_new_who_publishes_during_a_pause_is_silenced(media: FakeMediaServer, pair: Pair) -> None:
    call, (first, second), _ = _live(media, pair)
    call.drop(second)
    again = media.connect(call.room, f"{first.user.pk}:{first.id}")
    tell("track_published", call.room, again)
    assert all(track.muted for track in media.rooms[call.room][again.identity].tracks)


def test_the_host_lets_people_in_but_not_before_the_adults(media: FakeMediaServer, pair: Pair) -> None:
    held = protected_call(media, pair, waiting_room=True)
    call, (first, second), young = held.call, held.adults, held.young
    call.connect(first)
    call.join(young)
    moderation.admit(first.user, call.id, call.person(young).pk, now=timezone.now())
    assert call.person(young).state == ParticipantState.WAITING_FOR_SUPERVISORS
    call.connect(second)
    assert call.person(young).state == ParticipantState.ADMITTED


def test_the_call_ends_when_someone_cannot_be_removed(media: FakeMediaServer, pair: Pair) -> None:
    call, (first, _, third), _ = _live(media, pair, adults=3)
    media.broken = {"remove"}
    with committed():
        moderation.kick(first.user, call.id, call.person(third).pk, now=timezone.now())
    row = call.row()
    assert (row.state, row.ended_reason) == (CallState.ENDED, EndedReason.REMOVAL_FAILED)
    assert call.room not in media.rooms

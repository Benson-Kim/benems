"""Two vetted adults watch over every call with someone under eighteen."""

from __future__ import annotations

import itertools
import uuid
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import pytest
from django.db import OperationalError
from django.utils import timezone

from apps.calls.domain.call_rules import CallRole, CallState, EndedReason, MeetingKind, ParticipantState
from apps.calls.domain.errors import NotAdmittedError
from apps.calls.models import CallParticipant, CallSession
from apps.calls.services import enforcement, moderation, settling, watching
from apps.calls.services.access import lock_call
from apps.calls.services.media_server import NOTHING, MediaServerError, Present
from apps.identity.models import AppUser
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.calls.support import FakeMediaServer, Held, committed, plain_call, protected_call, tell
from tests.chat.support import Device, end_access, hold_account

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.security_authz,
    pytest.mark.usefixtures("application_role", "one_transaction_for_several", "calls_with_minors"),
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
    ends = call.row().safeguarding_grace_deadline_at
    assert ends is not None
    watching.end_overdue_pauses(ends)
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


@pytest.mark.parametrize("broken", [{"present"}, {"mute", "permit"}, {"mute"}, {"permit"}])
def test_a_pause_that_cannot_silence_everyone_ends_the_call(
    broken: set[str], media: FakeMediaServer, pair: Pair
) -> None:
    call, (_, second), _ = _live(media, pair)
    room = call.room
    media.broken = broken
    call.drop(second)
    row = call.row()
    assert (row.state, row.ended_reason) == (CallState.ENDED, EndedReason.MEDIA_UNREACHABLE)
    assert room not in media.rooms


def test_a_pause_asks_again_when_one_answer_is_lost(media: FakeMediaServer, pair: Pair) -> None:
    call, (_, second), _ = _live(media, pair)

    def lose_one() -> None:
        media.broken = {"present"}
        media.meanwhile["present"] = media.broken.clear

    media.meanwhile["set_metadata"] = lose_one
    call.drop(second)
    assert call.row().state == CallState.PAUSED
    assert all(one.permission == NOTHING for one in media.rooms[call.room].values())


def test_an_adult_whose_account_is_held_does_not_watch_over_the_call(media: FakeMediaServer, pair: Pair) -> None:
    call, (_, second), _ = _live(media, pair)
    hold_account(second.user)
    _at(timezone.now(), call)
    assert call.row().state == CallState.PAUSED
    assert call.person(second).state == ParticipantState.LEFT
    assert all(one.permission == NOTHING for one in media.rooms[call.room].values())


@pytest.mark.parametrize("looked", [1, 2])
def test_an_update_that_was_overtaken_by_a_pause_gives_nobody_their_rights_back(
    looked: int, media: FakeMediaServer, pair: Pair, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pause comes after the call was looked at, or after the last look before rights go out."""
    call, (_, second), young = _live(media, pair)
    identity = f"{young.user.pk}:{young.id}"
    media.rooms[call.room][identity] = replace(media.rooms[call.room][identity], permission=NOTHING)
    look, looks = enforcement._picture_now, itertools.count(1)

    def look_before_the_pause(call_id: uuid.UUID) -> enforcement.Picture:
        picture = look(call_id)
        if next(looks) == looked:
            call.drop(second)
        return picture

    monkeypatch.setattr(enforcement, "_picture_now", look_before_the_pause)
    enforcement.follow(call.id)
    assert call.row().state == CallState.PAUSED
    assert all(one.permission == NOTHING for one in media.rooms[call.room].values())


def test_a_call_that_cannot_be_checked_holds_up_no_other(
    media: FakeMediaServer, pair: Pair, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken, _, _ = plain_call(media)
    call, (_, second), _ = _live(media, pair)
    media.rooms[call.room].pop(f"{second.user.pk}:{second.id}")
    settle_call = settling.settle_call

    def fail_for_one(row: CallSession, now: datetime) -> list[str]:
        if row.pk == broken.id:
            raise OperationalError("lock timeout")
        return settle_call(row, now)

    monkeypatch.setattr(watching, "settle_call", fail_for_one)
    watching.check_calls(timezone.now() + timedelta(seconds=10))
    assert call.row().state == CallState.PAUSED


def test_a_pause_that_cannot_be_ended_holds_up_no_other(
    media: FakeMediaServer, pair: Pair, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = [_live(media, pair)]
    monkeypatch.setattr("tests.calls.support.allow_minors", lambda pair: None)
    calls.append(_live(media, pair))
    for call, (_, second), _ in calls:
        call.drop(second)
    end = watching._end_if_overdue
    failed: list[uuid.UUID] = []

    def fail_once(call_id: uuid.UUID, now: datetime) -> bool:
        if not failed:
            failed.append(call_id)
            raise OperationalError("lock timeout")
        return end(call_id, now)

    monkeypatch.setattr(watching, "_end_if_overdue", fail_once)
    with committed():
        watching.end_overdue_pauses(timezone.now() + timedelta(seconds=21))
    states = {call.id: call.row().state for call, _, _ in calls}
    assert states.pop(failed[0]) == CallState.PAUSED
    assert list(states.values()) == [CallState.ENDED]


def _two_live(media: FakeMediaServer, pair: Pair, monkeypatch: pytest.MonkeyPatch) -> list[tuple[Held, Device]]:
    """Each with its second adult."""
    first, (_, one), _ = _live(media, pair)
    monkeypatch.setattr("tests.calls.support.allow_minors", lambda pair: None)
    second, (_, two), _ = _live(media, pair)
    return [(first, one), (second, two)]


def _note_what_was_closed_before_each_end(media: FakeMediaServer, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    end, closed = settling.end_call, []

    def note(*given: Any, **named: Any) -> None:
        closed.append(media.times("delete_room"))
        end(*given, **named)

    monkeypatch.setattr(watching, "end_call", note)
    return closed


def test_all_overdue_pauses_end_before_the_first_room_is_closed(
    media: FakeMediaServer, pair: Pair, monkeypatch: pytest.MonkeyPatch
) -> None:
    both = _two_live(media, pair, monkeypatch)
    for call, second in both:
        call.drop(second)
    closed = _note_what_was_closed_before_each_end(media, monkeypatch)
    assert watching.end_overdue_pauses(timezone.now() + timedelta(seconds=21)) == 2
    assert closed == [0, 0]
    assert media.times("delete_room") == 2
    assert all(call.row().room_closed_at is not None for call, _ in both)


def test_all_calls_nobody_can_check_end_before_the_first_room_is_closed(
    media: FakeMediaServer, pair: Pair, monkeypatch: pytest.MonkeyPatch
) -> None:
    both = _two_live(media, pair, monkeypatch)
    closed = _note_what_was_closed_before_each_end(media, monkeypatch)
    media.broken = {"present"}
    for _ in range(2):
        watching.check_calls(timezone.now())
    assert closed == [0, 0]
    assert media.times("delete_room") == 2
    assert {call.row().ended_reason for call, _ in both} == {EndedReason.MEDIA_UNREACHABLE}


def test_calls_that_can_be_checked_do_not_wait_for_the_rooms_of_those_that_cannot(
    media: FakeMediaServer, pair: Pair, monkeypatch: pytest.MonkeyPatch
) -> None:
    (lost, _), (other, second) = _two_live(media, pair, monkeypatch)
    media.rooms[other.room].pop(f"{second.user.pk}:{second.id}")
    with rls_transaction(SYSTEM_CONTEXT):
        CallSession.objects.filter(pk=lost.id).update(unreachable_checks=watching.UNREACHABLE_CHECKS)
        CallParticipant.objects.filter(call=other.id).update(connected_at=timezone.now() - timedelta(minutes=1))
    present = media.present
    # Other threads ask the media server, and their connections do not see what this test has not committed
    lost_room, other_room = lost.room, other.room
    when_closing: list[str] = []

    def answer(room: str) -> list[Present]:
        if room == lost_room:
            raise MediaServerError(room)
        return present(room)

    monkeypatch.setattr(media, "present", answer)
    media.meanwhile["delete_room"] = lambda: when_closing.append(media.said(other_room)["state"])
    watching.check_calls(timezone.now())
    assert lost.row().ended_reason == EndedReason.MEDIA_UNREACHABLE
    assert when_closing == [CallState.PAUSED]


def test_someone_who_connects_after_the_watch_looked_is_silenced_by_its_pause(
    media: FakeMediaServer, pair: Pair, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The media server restarted. One adult was back when the watch looked, the minor a moment later."""
    call, (_, second), young = _live(media, pair)
    for gone in (second, young):
        media.rooms[call.room].pop(f"{gone.user.pk}:{gone.id}")
    with rls_transaction(SYSTEM_CONTEXT):
        CallParticipant.objects.filter(call=call.id, user=second.user).update(
            connected_at=timezone.now() - timedelta(minutes=1)
        )
    check = watching._check

    def check_late(*given: Any) -> None:
        call.arrive(young)
        check(*given)

    monkeypatch.setattr(watching, "_check", check_late)
    watching.check_calls(timezone.now())
    assert call.row().state == CallState.PAUSED
    there = media.rooms[call.room]
    assert f"{young.user.pk}:{young.id}" in there
    assert all(one.permission == NOTHING and all(track.muted for track in one.tracks) for one in there.values())


def test_someone_who_hangs_up_while_a_pause_silences_them_does_not_end_the_call(
    media: FakeMediaServer, pair: Pair, monkeypatch: pytest.MonkeyPatch
) -> None:
    call, (_, second), young = _live(media, pair)
    look = media.present

    def look_before_they_hang_up(room: str) -> list[Present]:
        there = look(room)
        media.rooms[room].pop(f"{young.user.pk}:{young.id}", None)
        return there

    monkeypatch.setattr(media, "present", look_before_they_hang_up)
    call.drop(second)
    assert call.row().state == CallState.PAUSED


def test_an_adult_who_no_longer_hosts_still_supervises_and_the_minor_never_hosts(
    media: FakeMediaServer, pair: Pair
) -> None:
    call, (first, second), young = _live(media, pair)
    call.drop(first)
    assert (call.person(first).call_role, call.person(second).call_role) == (CallRole.SUPERVISOR, CallRole.HOST)
    call.drop(second)
    assert call.person(young).call_role == CallRole.GUEST

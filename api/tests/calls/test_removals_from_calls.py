"""Someone who may no longer be in a call is out of it at once, whatever the media server does."""

from __future__ import annotations

import time
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.calls.domain.call_rules import CallState, EndedReason, ParticipantState
from apps.calls.domain.errors import NotAdmittedError
from apps.calls.services import moderation, watching
from apps.calls.services.media_server import TRIES
from apps.identity.models import RoleGrant
from apps.identity.services.grants import revoke_role_grant
from apps.identity.services.sessions import end_sessions
from apps.messaging.services.chat import devices, rooms
from apps.platform.domain.errors import ConflictError, PermissionDeniedError
from apps.platform.models import AuditEvent
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.calls.support import FakeMediaServer, Held, committed, committee_call, plain_call, tell
from tests.chat.support import Device, end_access
from tests.workspaces.support import administrator

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.security_authz,
    pytest.mark.usefixtures("application_role", "one_transaction_for_several"),
]


def _kick(call: Held, host: Device, person: Device) -> None:
    with committed():
        moderation.kick(host.user, call.id, call.person(person).pk, now=timezone.now())


def test_a_kicked_person_is_removed_and_the_others_need_new_keys(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.connect(one, two)
    before = call.row().chat_room.current_epoch
    _kick(call, one, two)
    assert ("remove", call.room, f"{two.user.pk}:{two.id}") in media.asked
    assert media.said(call.room)["required_min_mls_epoch"] == before + 1
    assert call.person(two).state == ParticipantState.KICKED
    with pytest.raises(PermissionDeniedError):
        call.join(two)
    with pytest.raises(NotAdmittedError):
        call.token(two)


def test_the_others_hear_of_it_in_time_even_when_the_removal_hangs_and_fails(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.connect(one, two)
    media.broken, media.slow = {"remove"}, {"remove": 0.4}
    media.said_at.clear()
    started = time.monotonic()
    _kick(call, one, two)
    assert media.said_at["set_metadata"] - started < 0.5
    assert media.said(call.room)["required_min_mls_epoch"] == call.talk.epoch + 1
    assert media.times("remove") >= TRIES


def test_a_kicked_person_who_comes_back_with_an_old_token_is_removed_at_once(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.connect(one, two)
    _kick(call, one, two)
    media.asked.clear()
    again = media.connect(call.room, f"{two.user.pk}:{two.id}")
    tell("participant_joined", call.room, again)
    assert ("remove", call.room, again.identity) in media.asked
    assert again.identity not in media.rooms[call.room]
    assert call.person(two).state == ParticipantState.KICKED
    with rls_transaction(SYSTEM_CONTEXT):
        event = AuditEvent.objects.get(action="calls.kicked_reconnect_blocked")
    assert (event.actor_id, event.outcome) == (two.user.pk, "denied")


def test_a_stranger_on_the_media_server_is_removed(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.connect(one, two)
    media.connect(call.room, "someone:else")
    watching.check_calls(timezone.now())
    assert set(media.rooms[call.room]) == {f"{device.user.pk}:{device.id}" for device in (one, two)}


def test_ending_someones_access_takes_them_out(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.connect(one, two)
    with rls_transaction(SYSTEM_CONTEXT):
        grant = RoleGrant.objects.get(user=two.user)
    with committed():
        revoke_role_grant(administrator(), grant.pk, "Left the programme")
    assert call.person(two).state == ParticipantState.EVICTED
    assert f"{two.user.pk}:{two.id}" not in media.rooms[call.room]
    assert media.said(call.room)["required_min_mls_epoch"] == call.talk.epoch + 1


def test_access_that_runs_out_takes_them_out(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.connect(one, two)
    now = timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(user=two.user).update(valid_until=now)
    with committed():
        assert watching.settle_expired_access(now - timedelta(seconds=1), now) == 1
    assert call.person(two).state == ParticipantState.EVICTED


def test_leaving_the_conversation_ends_their_part_in_its_call(media: FakeMediaServer) -> None:
    call, (one, two, _) = committee_call(media)
    call.connect(one, two)
    with committed():
        rooms.remove_participant(one.user, call.talk.room_id, two.user.pk, now=timezone.now())
    assert call.person(two).state == ParticipantState.EVICTED


def test_a_revoked_device_and_an_ended_sign_in_are_cut_off(media: FakeMediaServer) -> None:
    call, (one, two, three) = committee_call(media)
    call.connect(one, two, three)
    with committed():
        devices.revoke_device(two.user, two.id, now=timezone.now())
    assert call.person(two).state == ParticipantState.EVICTED
    with committed(), rls_transaction(SYSTEM_CONTEXT):
        end_sessions(three.user, "revoked", now=timezone.now())
    # They may sign in again and come back.
    assert call.person(three).state == ParticipantState.LEFT
    assert f"{three.user.pk}:{three.id}" not in media.rooms[call.room]


def test_only_a_host_moderates_and_nobody_removes_the_host(media: FakeMediaServer) -> None:
    call, (one, two, three) = committee_call(media)
    call.connect(one, two, three)
    now = timezone.now()
    with pytest.raises(PermissionDeniedError):
        _kick(call, two, three)
    with pytest.raises(PermissionDeniedError):
        moderation.mute_all(two.user, call.id, now=now)
    moderation.set_co_host(one.user, call.id, call.person(two).pk, True, now=now)
    with pytest.raises(PermissionDeniedError):
        _kick(call, two, one)
    with pytest.raises(PermissionDeniedError):
        moderation.set_co_host(two.user, call.id, call.person(three).pk, True, now=now)
    with pytest.raises(ConflictError):
        _kick(call, one, one)
    _kick(call, two, three)


def test_muting_everyone_takes_the_microphone_from_all_but_the_hosts(media: FakeMediaServer) -> None:
    call, (one, two, three) = committee_call(media)
    call.connect(one, two, three)
    with committed():
        moderation.mute_all(one.user, call.id, now=timezone.now())
    allowed = {identity: one_.permission for identity, one_ in media.rooms[call.room].items()}
    mine, theirs = allowed[f"{one.user.pk}:{one.id}"], allowed[f"{two.user.pk}:{two.id}"]
    assert mine is not None
    assert theirs is not None
    assert "microphone" in mine.sources
    assert "microphone" not in theirs.sources


def test_the_watch_ends_a_call_that_nobody_is_in(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.connect(one, two)
    media.rooms[call.room].clear()
    later = timezone.now() + timedelta(seconds=10)
    watching.check_calls(later)
    assert call.person(two).state == ParticipantState.LEFT
    watching.check_calls(later + timedelta(minutes=2))
    assert call.row().ended_reason == EndedReason.EVERYONE_LEFT


def test_a_call_nobody_answers_stops_ringing(media: FakeMediaServer) -> None:
    call, _, _ = plain_call(media)
    watching.check_calls(timezone.now() + timedelta(minutes=3))
    assert call.row().ended_reason == EndedReason.NOT_ANSWERED


def test_an_ordinary_call_outlives_a_media_server_that_does_not_answer(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.connect(one, two)
    media.broken = {"present"}
    for _ in range(3):
        watching.check_calls(timezone.now())
    assert call.row().state == CallState.LIVE
    end_access(two.user)
    media.broken = set()
    watching.check_calls(timezone.now())
    assert call.person(two).state == ParticipantState.EVICTED
    assert call.row().unreachable_checks == 0

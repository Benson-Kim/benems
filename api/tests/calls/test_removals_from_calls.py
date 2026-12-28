"""Someone who may no longer be in a call is out of it at once, whatever the media server does."""

from __future__ import annotations

import itertools
import time
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from django.db import OperationalError, connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services import records
from apps.calls.domain.call_rules import CallRole, CallState, EndedReason, ParticipantState
from apps.calls.domain.errors import NotAdmittedError
from apps.calls.services import calls, enforcement, joining, moderation, settling, watching
from apps.calls.services.media_server import TRIES
from apps.identity.domain.roles import Role, ScopeType, SensitivityTier
from apps.identity.models import RoleGrant, UserSession
from apps.identity.services.grants import revoke_role_grant
from apps.identity.services.sessions import end_sessions
from apps.messaging.domain.chat_rules import Capacity, RoomKind
from apps.messaging.services.chat import devices, rooms
from apps.platform.domain.errors import ConflictError, PermissionDeniedError
from apps.platform.http.etag import IfMatch, etag_for
from apps.platform.models import AuditEvent
from apps.platform.records import ExpectedVersion
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.calls.support import FakeMediaServer, Held, committed, committee_call, held, plain_call, tell
from tests.chat.support import Device, colleagues, device_of, end_access, grown_graduate, hold_account, talk
from tests.conftest import grant
from tests.people import graduate_scope, new_school, staff
from tests.workspaces.support import administrator, current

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


def test_a_sign_in_that_ran_out_ends_its_part(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.connect(one, two)
    now, session_id = timezone.now(), call.origin(two).session_id
    assert session_id is not None
    with rls_transaction(SYSTEM_CONTEXT):
        UserSession.objects.filter(pk=session_id).update(absolute_expires_at=now)
    watching.check_calls(now)
    assert call.person(two).state == ParticipantState.LEFT
    assert call.person(one).state == ParticipantState.CONNECTED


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


def test_someone_who_connects_while_other_calls_are_checked_stays_in(
    media: FakeMediaServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    slow, starter, _ = plain_call(media)
    slow.connect(starter)
    call, one, two = plain_call(media)
    call.connect(one)
    call.join(two)
    call.token(two)
    check, checked = watching._check, itertools.count()

    def arrive_during_the_first(*given: Any) -> None:
        if next(checked) == 0:
            call.arrive(two)
        check(*given)

    monkeypatch.setattr(watching, "_check", arrive_during_the_first)
    clock = itertools.count(0, 6)
    monkeypatch.setattr(watching, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    watching.check_calls(timezone.now())
    assert call.person(two).state == ParticipantState.CONNECTED
    assert f"{two.user.pk}:{two.id}" in media.rooms[call.room]


def test_an_old_list_does_not_bring_back_an_earlier_connection(
    media: FakeMediaServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    call, one, _ = plain_call(media)
    call.connect(one)
    check = watching._check

    def connect_again_first(*given: Any) -> None:
        call.token(one)
        call.arrive(one)
        check(*given)

    monkeypatch.setattr(watching, "_check", connect_again_first)
    watching.check_calls(timezone.now())
    assert call.person(one).media_session == media.rooms[call.room][f"{one.user.pk}:{one.id}"].sid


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


def test_a_sensitive_call_ends_when_nobody_can_tell_who_is_in_it(
    media: FakeMediaServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rooms, "_tier", lambda new, caller: SensitivityTier.RESTRICTED)
    call, one, two = plain_call(media)
    call.connect(one, two)
    media.broken = {"present"}
    for _ in range(2):
        watching.check_calls(timezone.now())
    assert call.row().ended_reason == EndedReason.MEDIA_UNREACHABLE


def test_a_person_waits_for_their_own_reads_before_the_audit_log(media: FakeMediaServer) -> None:
    """Whoever writes to the audit log holds up every other writer until they are done."""
    call, one, two = plain_call(media)
    call.connect(one, two)
    now, guest = timezone.now(), call.person(two).pk
    acts: dict[str, Callable[[], object]] = {
        "mute": lambda: moderation.set_muted(one.user, call.id, guest, True, now=now),
        "mute everyone": lambda: moderation.mute_all(one.user, call.id, now=now),
        "change": lambda: calls.change_call(
            one.user, call.id, {"is_locked": True}, IfMatch(frozenset({etag_for(call.row().version)})), now=now
        ),
        "join": lambda: joining.join_call(two.user, call.id, call.origin(two), now=now),
        "kick": lambda: moderation.kick(one.user, call.id, guest, now=now),
        "end": lambda: calls.end_for_all(one.user, call.id, now=now),
        "start": lambda: held(call.talk, media, one),
    }
    for name, act in acts.items():
        with CaptureQueriesContext(connection) as asked:
            act()
        writes = [query["sql"] for query in asked if query["sql"].startswith(("INSERT", "SELECT"))]
        locks = [at for at, sql in enumerate(writes) if 'FROM "calls_callsession"' in sql and "FOR " in sql]
        budget = [at for at, sql in enumerate(writes) if 'INSERT INTO "detection_readbudget"' in sql]
        audit = [at for at, sql in enumerate(writes) if 'INSERT INTO "platform_auditevent"' in sql]
        # Whoever has read too much can still end a call
        assert bool(budget) is (name != "end"), name
        assert not (budget and audit) or budget[0] < audit[0], name
        assert not (budget and locks) or locks[0] < budget[0], name


def test_one_call_that_cannot_be_settled_keeps_nobody_in_another(
    media: FakeMediaServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    place = new_school()
    (one, two), third = colleagues(place), device_of(staff(Role.MENTOR_SURVEY_COORDINATOR, place))
    both = [held(talk(other, one), media) for other in (two, third)]
    for call, other in zip(both, (two, third), strict=True):
        call.connect(other, one)
    settle = settling.settle
    failed: list[uuid.UUID] = []

    def fail_once(call_id: uuid.UUID, now: datetime) -> None:
        if not failed:
            failed.append(call_id)
            raise OperationalError("lock timeout")
        settle(call_id, now)

    monkeypatch.setattr(settling, "settle", fail_once)
    with committed(), rls_transaction(SYSTEM_CONTEXT):
        end_sessions(one.user, "revoked", now=timezone.now())
    states = {call.id: call.person(one).state for call in both}
    assert states.pop(failed[0]) == ParticipantState.CONNECTED
    assert list(states.values()) == [ParticipantState.LEFT]


def test_a_failure_in_telling_the_media_server_of_one_removal_does_not_stop_the_next(
    media: FakeMediaServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    place = new_school()
    (one, two), third = colleagues(place), device_of(staff(Role.MENTOR_SURVEY_COORDINATOR, place))
    both = [held(talk(other, one), media) for other in (two, third)]
    for call, other in zip(both, (two, third), strict=True):
        call.connect(other, one)
    follow = enforcement.follow
    failed: list[uuid.UUID] = []

    def fail_once(call_id: uuid.UUID, cut_off: Sequence[str] = ()) -> None:
        if not failed:
            failed.append(call_id)
            raise OperationalError("connection lost")
        follow(call_id, cut_off)

    monkeypatch.setattr(enforcement, "follow", fail_once)
    with rls_transaction(SYSTEM_CONTEXT):
        [grant] = RoleGrant.objects.filter(user=one.user)
    with committed():
        revoke_role_grant(administrator(), grant.pk, "Left the programme")
    assert {call.person(one).state for call in both} == {ParticipantState.EVICTED}
    still_there = {call.id for call in both if f"{one.user.pk}:{one.id}" in media.rooms[call.room]}
    assert still_there == set(failed)


def test_someone_held_is_cut_off_and_comes_back_once_released(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.connect(one, two)
    before = call.row().chat_room.current_epoch
    hold_account(two.user)
    with committed():
        settling.settle(call.id, timezone.now())
    assert call.person(two).state == ParticipantState.LEFT
    assert f"{two.user.pk}:{two.id}" not in media.rooms[call.room]
    assert media.said(call.room)["required_min_mls_epoch"] == before + 1

    call.talk.commit(one, removes=[1])
    hold_account(two.user, held=False)
    call.talk.commit(one, adds=[two])
    call.connect(two)
    assert call.person(two).state == ParticipantState.CONNECTED


@pytest.mark.parametrize("scope", ["the school", "the record"])
def test_a_graduate_whose_account_is_unlinked_is_out_of_the_call_at_once(scope: str, media: FakeMediaServer) -> None:
    school = new_school()
    user, row = grown_graduate(school)
    if scope == "the record":
        end_access(user)
        grant(user, Role.GRADUATE, ScopeType.GRADUATE, scope_id=graduate_scope(row).pk, scope_ref=row.kh_code)
        user = current(user)
    opener, graduate = device_of(staff(Role.MENTOR_SURVEY_COORDINATOR, school)), device_of(user)
    room = talk(opener, kind=RoomKind.GRADUATE_SUPPORT, beneficiary_id=row.pk)
    rooms.add_participant(opener.user, room.room_id, rooms.Invitee(user.pk, Capacity.BENEFICIARY), now=timezone.now())
    room.commit(opener, adds=[graduate])
    call = held(room, media)
    call.connect(opener, graduate)
    with rls_transaction(SYSTEM_CONTEXT):
        version = Beneficiary.objects.get(pk=row.pk).version
    system_admin = staff(Role.SYSTEM_ADMIN)
    with committed():
        records.unlink_account(system_admin, row.pk, ExpectedVersion(version))
    assert call.person(graduate).state == ParticipantState.EVICTED
    assert f"{user.pk}:{graduate.id}" not in media.rooms[call.room]
    assert media.said(call.room)["required_min_mls_epoch"] == room.epoch + 1


@pytest.mark.parametrize("told_by", ["a message", "the watch"])
def test_someone_else_hosts_when_the_host_drops_out(
    told_by: str, media: FakeMediaServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(watching, "CROSSING", timedelta(0))
    call, one, two = plain_call(media)
    call.connect(one, two)
    if told_by == "a message":
        call.drop(one)
    else:
        media.rooms[call.room].pop(f"{one.user.pk}:{one.id}")
        watching.check_calls(timezone.now())
    assert (call.person(one).call_role, call.person(two).call_role) == (CallRole.PARTICIPANT, CallRole.HOST)

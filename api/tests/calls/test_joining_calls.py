"""Starting a call, coming in, and the token that opens the media server."""

from __future__ import annotations

import base64
import json
import uuid
from datetime import timedelta

import pytest
from django.conf import settings
from django.core.management import call_command
from django.db.models import F
from django.utils import timezone

from apps.calls.domain import call_rules as rules
from apps.calls.domain.call_rules import CallRole, CallState, EndedReason, MeetingKind, ParticipantState
from apps.calls.domain.errors import CallEndedError, CallLockedError, KeysBehindError, NotAdmittedError
from apps.calls.models import CallSession, JoinTokenIssue
from apps.calls.services import calls, joining, moderation, settling, watching
from apps.identity.domain.roles import Role
from apps.identity.services.sessions import end_sessions
from apps.messaging.domain.errors import NotInEncryptionError
from apps.messaging.models import ChatRoom
from apps.platform.domain.errors import (
    AuthRequiredError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from apps.platform.http.etag import IfMatch, etag_for
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.calls.support import (
    FakeMediaServer,
    call_with_someone_under_age,
    committed,
    committee_call,
    held,
    origin,
    plain_call,
)
from tests.chat.support import colleagues, device_of, talk
from tests.conftest import under
from tests.people import new_school

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.security_authz,
    pytest.mark.usefixtures("application_role", "one_transaction_for_several"),
]


def _read(token: str) -> dict[str, object]:
    body = token.split(".")[1]
    found: dict[str, object] = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    return found


def test_a_token_lasts_under_a_minute_and_names_nobody(media: FakeMediaServer) -> None:
    call, one, _ = plain_call(media)
    call.join(one)
    before = int(timezone.now().timestamp())
    issued = call.token(one)
    claims = _read(issued.token)
    # A removal cancels what started before it, so a token must not look older than it is
    assert int(str(claims["nbf"])) >= before
    assert claims["sub"] == f"{one.user.pk}:{one.id}"
    assert int(str(claims["exp"])) - int(str(claims["nbf"])) == 55
    assert claims["iss"] == settings.MEDIA_API_KEY
    assert one.user.email not in json.dumps(claims)
    assert (one.user.display_name or "?") not in json.dumps(claims)
    video = claims["video"]
    assert isinstance(video, dict)
    assert video["room"] == call.room
    assert video["canPublishData"] is False
    assert "roomAdmin" not in video
    with rls_transaction(SYSTEM_CONTEXT):
        kept = JoinTokenIssue.objects.get()
    assert kept.exp - kept.nbf == timedelta(seconds=55)
    assert str(claims["jti"]) not in kept.token_jti_sha256


def test_every_token_after_the_first_stands_for_a_new_connection(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.join(one)
    call.join(two)
    assert [call.token(one).rejoin_seq for _ in range(3)] == [0, 1, 2]
    assert call.token(two).rejoin_seq == 0


def test_a_call_goes_live_when_someone_connects_and_ends_once(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    assert call.row().state == CallState.RINGING
    call.connect(one, two)
    assert call.row().state == CallState.LIVE
    with committed():
        calls.end_for_all(one.user, call.id, now=timezone.now())
    calls.end_for_all(one.user, call.id, now=timezone.now())
    row = call.row()
    assert (row.state, row.ended_reason) == (CallState.ENDED, EndedReason.BY_HOST)
    assert media.times("delete_room") == 1
    assert call.person(two).state == ParticipantState.LEFT
    with pytest.raises(CallEndedError):
        call.join(two)


def test_starting_the_same_call_twice_starts_one(media: FakeMediaServer) -> None:
    one, two = colleagues()
    room = talk(one, two)
    new = calls.NewCall(uuid.uuid4(), room.room_id, one.id, topic="Weekly check")
    for _ in range(2):
        assert calls.open_call(one.user, new, now=timezone.now()).topic == "Weekly check"
    with pytest.raises(ConflictError, match="already open"):
        held(room, media, two)
    with rls_transaction(SYSTEM_CONTEXT):
        row = CallSession.objects.get()
        assert "Weekly" not in row.sealed_topic


def test_two_calls_that_start_together_leave_one_with_an_answer(
    media: FakeMediaServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The other call is not there yet when it is looked for, and is by the time this one is written."""
    call, _, two = plain_call(media)
    monkeypatch.setattr(calls, "_refuse_second", lambda room: None)
    with pytest.raises(ConflictError, match="already open"):
        held(call.talk, media, two)


def test_keys_that_change_while_a_token_is_made_are_asked_for_again(
    media: FakeMediaServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    call, one, _ = plain_call(media)
    call.join(one)

    def change_keys(room: object, device: object) -> int:
        ChatRoom.objects.filter(pk=call.talk.room_id).update(current_epoch=F("current_epoch") + 1)
        return 0

    monkeypatch.setattr(joining, "_leaf", change_keys)
    with pytest.raises(KeysBehindError):
        call.token(one)


def test_a_planned_call_waits_for_its_time(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media, scheduled_for=timezone.now() + timedelta(days=1))
    now = timezone.now()
    with pytest.raises(ConflictError, match="has not started"):
        call.join(two)
    with pytest.raises(ConflictError):
        calls.start_scheduled(two.user, call.id, now=now)
    assert calls.start_scheduled(one.user, call.id, now=now).call.state == CallState.RINGING
    call.connect(two)
    with pytest.raises(ValidationError):
        plain_call(media, scheduled_for=now - timedelta(minutes=1))


def test_a_call_reads_like_nothing_to_anyone_outside_its_conversation(media: FakeMediaServer) -> None:
    call, one, _ = plain_call(media)
    stranger, _ = colleagues(new_school())
    for act in (
        lambda: calls.get_call(stranger.user, call.id, now=timezone.now()),
        lambda: call.join(stranger),
        lambda: call.token(stranger),
        lambda: calls.end_for_all(stranger.user, call.id, now=timezone.now()),
    ):
        with pytest.raises(NotFoundError):
            act()
    assert calls.list_calls(stranger.user, now=timezone.now()) == []
    assert [view.call.pk for view in calls.list_calls(one.user, now=timezone.now())] == [call.id]


@pytest.mark.parametrize("role", [None, Role.GRADUATE, Role.GRADUATE_FACILITATOR])
def test_someone_under_age_is_refused_in_an_ordinary_call(role: Role | None, media: FakeMediaServer) -> None:
    call, young, taking_part = call_with_someone_under_age(media, role=role)
    with under(taking_part), pytest.raises(PermissionDeniedError, match="Two adults"):
        call.join(young)
    with rls_transaction(SYSTEM_CONTEXT):
        assert not call.row().participants.filter(user=young.user).exists()


def test_a_device_outside_the_encryption_gets_no_token(media: FakeMediaServer) -> None:
    call, one, _ = plain_call(media)
    second = device_of(one.user)
    with pytest.raises(NotInEncryptionError):
        call.join(second)


def test_someone_waits_until_a_host_lets_them_in(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media, waiting_room=True)
    call.connect(one)
    waiting = call.join(two)
    assert waiting.me is not None
    assert waiting.me.state == ParticipantState.WAITING_ROOM
    assert [person.user_id for person in waiting.people] == [two.user.pk]
    with pytest.raises(NotAdmittedError):
        call.token(two)
    with committed():
        moderation.admit(one.user, call.id, waiting.me.pk, now=timezone.now())
    call.token(two)


def test_a_locked_call_takes_back_only_people_who_were_in_it(media: FakeMediaServer) -> None:
    call, (one, two, three) = committee_call(media)
    call.connect(one, two)
    version = call.row().version
    guard = IfMatch(frozenset({etag_for(version)}))
    calls.change_call(one.user, call.id, {"is_locked": True}, guard, now=timezone.now())
    call.drop(two)
    call.join(two)
    with pytest.raises(CallLockedError):
        call.join(three)


def test_another_device_takes_the_place_of_the_first(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    second = device_of(two.user)
    call.talk.commit(one, adds=[second])
    call.connect(one, two)
    call.join(second)
    assert f"{two.user.pk}:{two.id}" not in media.rooms[call.room]
    with pytest.raises(NotAdmittedError):
        call.token(two)
    call.token(second)


def test_a_token_needs_the_live_sign_in_it_is_asked_from(media: FakeMediaServer) -> None:
    call, one, _ = plain_call(media)
    call.join(one)
    with rls_transaction(SYSTEM_CONTEXT):
        end_sessions(one.user, "revoked", now=timezone.now())
    with pytest.raises(AuthRequiredError):
        call.token(one)
    with pytest.raises(AuthRequiredError):
        joining.issue_token(one.user, call.id, joining.Caller(one.id, None), now=timezone.now())
    call.origins[one.id] = origin(one)
    call.join(one)
    call.token(one)


def test_no_token_while_the_keys_are_behind(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.connect(one, two)
    with committed():
        moderation.kick(one.user, call.id, call.person(two).pk, now=timezone.now())
    with pytest.raises(KeysBehindError):
        call.token(one)
    call.talk.commit(one)
    assert call.token(one).epoch == call.row().required_min_mls_epoch


def test_the_host_hands_over_when_leaving(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.connect(one, two)
    with committed():
        joining.leave_call(one.user, call.id, one.id, now=timezone.now())
    assert call.person(two).role == CallRole.HOST
    assert call.person(one).role == CallRole.PARTICIPANT


@pytest.mark.parametrize("waited", [timedelta(0), rules.STARTER_COMES])
def test_whoever_started_the_call_hosts_it_unless_they_stay_away(waited: timedelta, media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.connect(two)
    with committed():
        settling.settle(call.id, timezone.now() + waited)
    hosts, other = (one, two) if waited == timedelta(0) else (two, one)
    call.connect(one)
    assert (call.person(hosts).role, call.person(other).role) == (CallRole.HOST, CallRole.PARTICIPANT)


def test_a_device_that_was_replaced_cannot_take_the_other_out(media: FakeMediaServer) -> None:
    call, one, _ = plain_call(media)
    call.connect(one)
    with committed():
        joining.leave_call(one.user, call.id, uuid.uuid4(), now=timezone.now())
    assert call.person(one).state == ParticipantState.CONNECTED


def test_the_kind_of_call_follows_the_conversation(media: FakeMediaServer) -> None:
    for kind in (MeetingKind.BOARD, MeetingKind.SAFEGUARDED_MINOR, MeetingKind.DONOR_BRIEFING):
        with pytest.raises(ValidationError):
            plain_call(media, kind=kind)
    with pytest.raises(ValidationError):
        plain_call(media, is_recorded=True)


def test_a_token_that_crosses_with_the_end_of_the_call_opens_nothing(media: FakeMediaServer) -> None:
    call, one, _ = plain_call(media)
    call.join(one)
    make = media.create_room

    def end_first(room: str, metadata: str, max_people: int) -> None:
        calls.end_for_all(one.user, call.id, now=timezone.now())
        make(room, metadata, max_people)

    media.create_room = end_first  # type: ignore[method-assign]
    with pytest.raises(CallEndedError):
        call.token(one)
    assert call.room not in media.rooms


def test_the_watch_can_make_a_single_round(media: FakeMediaServer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(watching, "CROSSING", timedelta(0))
    call, one, two = plain_call(media)
    call.connect(one, two)
    media.rooms[call.room].clear()
    call_command("watch_calls", "--once")
    assert call.person(one).state == ParticipantState.LEFT

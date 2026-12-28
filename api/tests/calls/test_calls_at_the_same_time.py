"""Changes to one call that arrive together, on separate connections, with every lock taken in its order."""

from __future__ import annotations

import json
import uuid

import pytest
from django.utils import timezone

from apps.calls.domain.call_rules import CallState, EndedReason, ParticipantState
from apps.calls.models import CallSession, WebhookReceipt
from apps.calls.services import calls, moderation, watching
from apps.calls.services.webhooks import receive
from apps.messaging.services.chat import devices
from apps.platform.domain.errors import ConflictError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.calls.support import FakeMediaServer, message, plain_call, protected_call, signed
from tests.chat.support import colleagues, talk
from tests.chat.test_reports import custodian
from tests.concurrency import together
from tests.people import on_server_database

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.security_authz,
    pytest.mark.skipif(not on_server_database(), reason="Needs real row locks."),
]


def test_two_people_who_start_a_call_together_start_one(media: FakeMediaServer) -> None:
    one, two = colleagues()
    room = talk(one, two)
    results = together(
        *(
            lambda who=who: calls.open_call(
                who.user, calls.NewCall(uuid.uuid4(), room.room_id, who.id), now=timezone.now()
            )
            for who in (one, two)
        )
    )
    assert [type(result) for result in results if isinstance(result, Exception)] == [ConflictError]
    with rls_transaction(SYSTEM_CONTEXT):
        assert CallSession.objects.count() == 1


def test_tokens_asked_for_together_never_share_a_sequence(media: FakeMediaServer) -> None:
    call, one, _ = plain_call(media)
    call.join(one)
    results = together(*(lambda: call.token(one) for _ in range(4)))
    assert not [result for result in results if isinstance(result, Exception)], results
    assert sorted(result.rejoin_seq for result in results) == [0, 1, 2, 3]  # type: ignore[attr-defined]


def test_the_same_message_twice_at_once_counts_once(media: FakeMediaServer) -> None:
    call, one, _ = plain_call(media)
    call.join(one)
    present = media.connect(call.room, f"{one.user.pk}:{one.id}")
    body = json.dumps(message("participant_joined", call.room, present)).encode("utf-8")
    results = together(*(lambda: receive(signed(body), body, now=timezone.now()) for _ in range(2)))
    assert sorted(map(str, results)) == ["False", "True"]
    with rls_transaction(SYSTEM_CONTEXT):
        assert WebhookReceipt.objects.count() == 1


def test_removals_from_every_side_take_their_locks_in_one_order(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.connect(one, two)
    person = call.person(two)
    results = together(
        lambda: moderation.kick(one.user, call.id, person.pk, now=timezone.now()),
        lambda: devices.revoke_device(two.user, two.id, now=timezone.now()),
        lambda: watching.check_calls(timezone.now()),
        lambda: watching.check_calls(timezone.now()),
    )
    assert not [result for result in results if isinstance(result, Exception)], results
    assert call.person(two).state in {ParticipantState.KICKED, ParticipantState.EVICTED}
    assert f"{two.user.pk}:{two.id}" not in media.rooms[call.room]


@pytest.mark.usefixtures("calls_with_minors")
def test_two_watches_and_a_message_pause_a_call_once(media: FakeMediaServer) -> None:
    pair = custodian("First custodian"), custodian("Second custodian")
    held = protected_call(media, pair)
    call, second = held.call, held.adults[1]
    call.connect(*held.adults, held.young)
    gone = media.rooms[call.room].pop(f"{second.user.pk}:{second.id}")
    body = json.dumps(message("participant_left", call.room, gone)).encode("utf-8")
    later = timezone.now() + watching.CROSSING
    results = together(
        lambda: receive(signed(body), body, now=timezone.now()),
        lambda: watching.check_calls(later),
        lambda: watching.check_calls(later),
    )
    assert not [result for result in results if isinstance(result, Exception)], results
    row = call.row()
    assert (row.state, row.safeguarding_pause_count) == (CallState.PAUSED, 1)
    deadline = row.safeguarding_grace_deadline_at
    assert deadline is not None
    together(*(lambda: watching.end_overdue_pauses(deadline) for _ in range(2)))
    assert call.row().ended_reason == EndedReason.CHAPERONE_MINIMUM_LOST

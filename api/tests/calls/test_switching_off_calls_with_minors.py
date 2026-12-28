"""Calls with someone under eighteen need a switch of their own. Without it a media server and the policy for
conversations are not enough."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.calls.domain.call_rules import CallState, EndedReason
from apps.calls.services import calls, settling
from apps.identity.models import AppUser
from apps.messaging.domain.chat_rules import MinorPolicy
from apps.messaging.services.chat.removals import policy_for_minors
from apps.platform.domain.errors import PermissionDeniedError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.calls.support import FakeMediaServer, Protected, committed, committee_call, held, protected_call

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.security_authz,
    pytest.mark.usefixtures("application_role", "one_transaction_for_several"),
]
Pair = tuple[AppUser, AppUser]
REFUSAL = "Calls are not available in this conversation"
LATER = timedelta(hours=1)
MadeBefore = Callable[..., Protected]


@pytest.fixture
def made_before(media: FakeMediaServer, pair: Pair, settings: Any, calls_with_minors: None) -> MadeBefore:
    """A call from when they were allowed. ``connected`` says that everyone is in it."""

    def make(*, connected: bool = False, planned: bool = False) -> Protected:
        found = protected_call(media, pair, **({"scheduled_for": timezone.now() + LATER} if planned else {}))
        if connected:
            found.call.connect(*found.adults, found.young)
        settings.ENABLE_CALLS_WITH_MINORS = False
        with rls_transaction(SYSTEM_CONTEXT):
            assert policy_for_minors() != MinorPolicy.GUARDIAN_ONLY
        return found

    return make


@pytest.mark.parametrize("ahead", [None, 2 * LATER], ids=["now", "planned"])
def test_none_is_opened(made_before: MadeBefore, media: FakeMediaServer, ahead: timedelta | None) -> None:
    room, host = (found := made_before(planned=True)).call.talk, found.adults[0]
    assert calls.can_open_in(host.user, room.room_id, now=timezone.now()) is False
    with pytest.raises(PermissionDeniedError, match=REFUSAL):
        held(room, media, host, scheduled_for=ahead and timezone.now() + ahead)


def test_a_planned_one_does_not_start(made_before: MadeBefore) -> None:
    found = made_before(planned=True)
    with pytest.raises(PermissionDeniedError, match=REFUSAL):
        calls.start_scheduled(found.adults[0].user, found.call.id, now=timezone.now())
    assert found.call.row().state == CallState.SCHEDULED


def test_nobody_joins_one(made_before: MadeBefore) -> None:
    found = made_before()
    with pytest.raises(PermissionDeniedError, match=REFUSAL):
        found.call.join(found.adults[0])


def test_nobody_gets_another_token_for_one(made_before: MadeBefore) -> None:
    found = made_before(connected=True)
    with pytest.raises(PermissionDeniedError, match=REFUSAL):
        found.call.token(found.adults[0])


def test_one_that_is_running_ends_at_the_next_look(made_before: MadeBefore, media: FakeMediaServer) -> None:
    call = made_before(connected=True).call
    room = call.room
    with committed():
        settling.settle(call.id, timezone.now())
    assert (call.row().state, call.row().ended_reason) == (CallState.ENDED, EndedReason.CANCELLED)
    assert room not in media.rooms


def test_other_calls_go_on(media: FakeMediaServer) -> None:
    call, (chair, secretary, _) = committee_call(media)
    call.connect(chair, secretary)
    with committed():
        settling.settle(call.id, timezone.now())
    assert call.row().state == CallState.LIVE
    assert calls.can_open_in(chair.user, call.talk.room_id, now=timezone.now()) is True

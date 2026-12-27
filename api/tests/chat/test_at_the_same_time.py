"""Changes to one room that arrive together, on separate connections."""

from __future__ import annotations

import pytest
from django.utils import timezone

from apps.messaging.domain.errors import MemberRemovalRequiredError, StaleEpochError
from apps.messaging.models import ChatEnvelope, ChatRoomDeviceLeaf, PendingMemberRemoval
from apps.messaging.services.chat import devices, reports
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.chat.support import Talk, colleagues, device_of, talk
from tests.chat.test_reports import reported
from tests.concurrency import together
from tests.people import on_server_database

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.security_authz,
    pytest.mark.skipif(not on_server_database(), reason="Needs real row locks."),
]


def test_one_of_two_commits_for_the_same_epoch_wins() -> None:
    one, two = colleagues()
    room = talk(one, two)
    first, second = (Talk(room.room_id, room.group_id, one, room.epoch) for _ in range(2))
    results = together(lambda: first.commit(one), lambda: second.commit(two, leaf=1))
    assert [type(result) for result in results if isinstance(result, Exception)] == [StaleEpochError]
    assert room.row().current_epoch == room.epoch + 1


def test_a_key_change_and_a_device_removal_never_leave_the_removed_device_inside_unnoticed() -> None:
    one, two = colleagues()
    spare = device_of(two.user)
    room = talk(one, two)
    room.commit(two, leaf=1, adds=[spare])
    changing = Talk(room.room_id, room.group_id, one, room.epoch)
    results = together(
        lambda: changing.commit(one), lambda: devices.revoke_device(two.user, spare.id, now=timezone.now())
    )
    assert not isinstance(results[1], Exception), results
    assert results[0] is None or isinstance(results[0], ChatEnvelope | MemberRemovalRequiredError)
    after = room.row()
    assert after.heal_required
    room.epoch = after.current_epoch
    with pytest.raises(MemberRemovalRequiredError):
        room.say(two)
    room.commit(one, removes=[2])
    with rls_transaction(SYSTEM_CONTEXT):
        assert not PendingMemberRemoval.objects.filter(closed_at__isnull=True).exists()
        assert not ChatRoomDeviceLeaf.objects.filter(device=spare.id, removed_epoch__isnull=True).exists()


def test_messages_sent_together_are_numbered_without_gaps() -> None:
    one, two = colleagues()
    room = talk(one, two)
    results = together(*(lambda who=who: room.say(who) for who in (one, two, one, two)))
    assert not [result for result in results if isinstance(result, Exception)]
    with rls_transaction(SYSTEM_CONTEXT):
        numbers = list(ChatEnvelope.objects.order_by("room_seq").values_list("room_seq", flat=True))
    assert numbers == list(range(1, len(numbers) + 1))


def test_reports_and_messages_together_take_their_locks_in_one_order() -> None:
    one, two = colleagues()
    room = talk(one, two)
    about = [reported(room, two) for _ in range(2)]
    results = together(
        *(lambda new=new: reports.submit_report(one.user, new, now=timezone.now()) for new in about),
        lambda: room.say(two),
        lambda: devices.revoke_device(two.user, two.id, now=timezone.now()),
    )
    # The message may lose the race against its own device being removed, and nothing else may fail.
    assert not [found for found in (*results[:2], results[3]) if isinstance(found, Exception)], results

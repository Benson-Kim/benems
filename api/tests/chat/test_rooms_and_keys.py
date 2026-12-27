"""Who gets into a conversation and its encryption, and what happens to both when their access ends."""

from __future__ import annotations

import os
import uuid
from dataclasses import replace
from datetime import datetime
from itertools import pairwise

import pytest
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services import records
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser
from apps.messaging.domain import chat_rules
from apps.messaging.domain.chat_rules import CLAIMS_PER_HOUR, Capacity, RoomKind
from apps.messaging.domain.errors import InvalidWireError, MemberRemovalRequiredError, StaleEpochError
from apps.messaging.models import ChatEnvelope, ChatKeyTransparencyEntry, ChatRoom, ChatRoomDeviceLeaf, DeviceKeyPackage
from apps.messaging.services.chat import devices, messages, rooms, upkeep
from apps.messaging.services.chat.removals import Settled, settle
from apps.messaging.services.chat.upkeep import settle_rooms
from apps.platform.domain.errors import (
    CompartmentRequiredError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    ValidationError,
)
from apps.platform.models import AuditEvent
from apps.platform.records import ExpectedVersion
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.services.restore_runs import close_everything
from tests.chat.support import (
    Device,
    Talk,
    colleagues,
    device_of,
    end_access,
    group_info,
    grown_graduate,
    head_bytes,
    hold_account,
    talk,
)
from tests.conftest import context_of, grant
from tests.people import graduate_scope, new_beneficiary, new_school, staff
from tests.workspaces.support import current

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.security_authz,
    pytest.mark.usefixtures("application_role", "one_transaction_for_several"),
]


def places(room: Talk) -> dict[int, uuid.UUID]:
    with rls_transaction(SYSTEM_CONTEXT):
        rows = ChatRoomDeviceLeaf.objects.filter(room=room.room_id, removed_epoch__isnull=True)
        return dict(rows.values_list("leaf_index", "device_id"))


def test_two_colleagues_talk_and_a_stranger_sees_nothing() -> None:
    school = new_school()
    one, two = colleagues(school)
    room = talk(one, two)
    sent, _ = room.say(two)

    seen = messages.list_envelopes(one.user, room.room_id, after_seq=0, limit=50, now=timezone.now())
    assert seen.items[-1].id == sent.id
    assert places(room) == {0: one.id, 1: two.id}

    stranger = staff(Role.MENTOR_SURVEY_COORDINATOR, school)
    with pytest.raises(NotFoundError):
        rooms.get_room(stranger, room.room_id, now=timezone.now())
    with pytest.raises(NotFoundError):
        messages.list_envelopes(stranger, room.room_id, after_seq=0, limit=50, now=timezone.now())


def test_someone_from_another_school_cannot_be_let_in() -> None:
    one, _ = colleagues()
    with pytest.raises(PermissionDeniedError):
        talk(one, device_of(staff(Role.MENTOR_SURVEY_COORDINATOR, new_school())))


def test_a_repeated_send_adds_nothing_and_another_message_cannot_take_its_id() -> None:
    one, two = colleagues()
    room = talk(one, two)
    sent, revealed = room.say(one)
    again = messages.NewMessage(sent.id, one.id, bytes(sent.mls_wire_bytes), bytes(sent.franking_commitment or b""))
    assert messages.send_message(one.user, room.room_id, again, now=timezone.now()).room_seq == sent.room_seq
    assert revealed.envelope_id == sent.id
    with pytest.raises((ConflictError, InvalidWireError)):
        messages.send_message(one.user, room.room_id, replace(again, commitment=os.urandom(32)), now=timezone.now())


def test_a_message_for_an_older_epoch_is_refused() -> None:
    one, two = colleagues()
    room = talk(one, two)
    room.commit(one)
    room.epoch -= 1
    with pytest.raises(StaleEpochError):
        room.say(two)


def test_losing_access_stops_every_send_until_a_commit_takes_the_device_out() -> None:
    one, two = colleagues()
    room = talk(one, two)
    end_access(two.user)

    with pytest.raises(MemberRemovalRequiredError) as refusal:
        room.say(one)
    assert refusal.value.details["leaf_indexes"] == [1]
    assert room.row().heal_required
    with pytest.raises(MemberRemovalRequiredError):
        room.commit(one)

    room.commit(one, removes=[1])
    assert not room.row().heal_required
    assert places(room) == {0: one.id}
    room.say(one)


@pytest.mark.parametrize("scope", ["the school", "the record"])
def test_a_graduate_whose_account_is_unlinked_is_out_of_the_conversation_at_once(scope: str) -> None:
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
    room.say(graduate)

    with rls_transaction(SYSTEM_CONTEXT):
        version = Beneficiary.objects.get(pk=row.pk).version
    records.unlink_account(staff(Role.SYSTEM_ADMIN), row.pk, ExpectedVersion(version))
    user = current(user)
    with pytest.raises((NotFoundError, CompartmentRequiredError)):
        rooms.get_room(user, room.room_id, now=timezone.now())
    with rls_transaction(context_of(user)):
        assert not ChatEnvelope.objects.exists()
        assert not ChatRoom.objects.exists()
    with pytest.raises(MemberRemovalRequiredError):
        room.say(opener)
    room.commit(opener, removes=[1])
    room.say(opener)


def test_a_graduate_takes_part_in_a_conversation_about_a_duplicate_of_their_record() -> None:
    school = new_school()
    user, kept = grown_graduate(school)
    opener, graduate = device_of(staff(Role.MENTOR_SURVEY_COORDINATOR, school)), device_of(user)
    duplicate = new_beneficiary(school)
    room = talk(opener, kind=RoomKind.GRADUATE_SUPPORT, beneficiary_id=duplicate.pk)
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=duplicate.pk).update(
            merged_into=kept, archived_at=timezone.now(), archive_reason="Merged as a duplicate."
        )
    rooms.add_participant(opener.user, room.room_id, rooms.Invitee(user.pk, Capacity.BENEFICIARY), now=timezone.now())
    room.commit(opener, adds=[graduate])
    room.say(graduate)
    with rls_transaction(context_of(user)):
        assert ChatEnvelope.objects.filter(room=room.room_id).exists()


def test_the_regular_check_finds_access_that_ended_while_nobody_wrote() -> None:
    one, two = colleagues()
    room = talk(one, two)
    end_access(two.user)
    assert settle_rooms(timezone.now()) == (1, 0)
    assert room.row().heal_required
    assert settle_rooms(timezone.now()) == (0, 0)


def test_people_keep_their_place_while_a_restore_holds_every_account() -> None:
    one, two = colleagues()
    room = talk(one, two)
    room.say(two)
    close_everything(now=timezone.now())
    assert settle_rooms(timezone.now()) == (1, 0)
    assert settle_rooms(timezone.now()) == (0, 0)
    for person in (one, two):
        hold_account(person.user, held=False)

    shown = rooms.get_room(two.user, room.room_id, now=timezone.now())
    assert {member.user_id for member in shown.members} == {one.user.pk, two.user.pk}
    assert [member.user_id for member in shown.members if member.is_manager] == [one.user.pk]
    room.commit(one, leaf=None, removes=[0], signer=0)
    room.commit(one, leaf=0, removes=[1])
    room.commit(two, leaf=None, signer=1)
    room.say(two)


def test_someone_held_is_taken_out_of_the_encryption_and_let_in_again_once_released() -> None:
    one, two = colleagues()
    room = talk(one, two)
    hold_account(two.user)
    with pytest.raises(MemberRemovalRequiredError):
        room.say(one)
    room.commit(one, removes=[1])
    room.say(one)
    with pytest.raises(ConflictError):
        room.commit(one, adds=[two])

    hold_account(two.user, held=False)
    room.commit(one, adds=[two])
    room.say(two)


def test_the_regular_check_goes_on_after_a_room_it_cannot_settle(monkeypatch: pytest.MonkeyPatch) -> None:
    pairs = [colleagues(), colleagues()]
    talks = [talk(*pair) for pair in pairs]
    for _, leaving in pairs:
        end_access(leaving.user)
    first = min(one.room_id for one in talks)

    def sometimes(room: ChatRoom, now: datetime) -> Settled:
        if room.pk == first:
            raise RuntimeError("This room cannot be settled.")
        return settle(room, now)

    monkeypatch.setattr(upkeep, "settle", sometimes)
    assert settle_rooms(timezone.now()) == (1, 1)
    with rls_transaction(SYSTEM_CONTEXT):
        event = AuditEvent.objects.get(action="chat_room.access_ended")
    assert event.resource_id == str(max(one.room_id for one in talks))


def test_nobody_can_take_out_someone_who_may_stay() -> None:
    one, two = colleagues()
    room = talk(one, two)
    with pytest.raises(InvalidWireError):
        room.commit(two, leaf=1, removes=[0])


def test_a_revoked_device_must_leave_and_rejoining_gives_a_device_its_place_back() -> None:
    one, two = colleagues()
    spare = device_of(two.user)
    room = talk(one, two)
    room.commit(two, leaf=1, adds=[spare])
    devices.revoke_device(two.user, spare.id, now=timezone.now())
    with pytest.raises(MemberRemovalRequiredError):
        room.say(two)
    room.commit(one, removes=[2])

    room.commit(two, leaf=None, removes=[1], signer=1)
    assert places(room) == {0: one.id, 1: two.id}
    room.say(two)


def test_a_device_that_rejoins_gives_up_its_old_place() -> None:
    one, two = colleagues()
    room = talk(one, two)
    with pytest.raises(InvalidWireError):
        room.commit(two, leaf=None, signer=2)


def test_a_commit_that_saw_another_key_log_is_refused() -> None:
    one, two = colleagues()
    room = talk(one, two)
    forked = head_bytes()[:8] + os.urandom(32)
    with pytest.raises(ConflictError):
        room.commit(one, head=forked)
    old = head_bytes()
    third = device_of(two.user)
    with pytest.raises(ConflictError):
        room.commit(one, adds=[third], head=old)


def test_a_room_is_described_with_the_key_log_its_last_change_saw() -> None:
    one, two = colleagues()
    room = talk(one, two)
    older = room.head
    device_of(two.user)
    for described in (older, older[:8] + os.urandom(32), b""):
        with pytest.raises(InvalidWireError):
            room.commit(one, described=described)
    # Whoever rejoins shows the log it saw in its own change, and leaves the room's as it is
    with pytest.raises(InvalidWireError):
        room.commit(two, leaf=None, removes=[1], signer=1, described=head_bytes())
    room.commit(two, leaf=None, removes=[1], signer=1)
    assert room.head == older
    room.commit(one)
    assert room.head == head_bytes()


def test_a_room_starts_with_the_key_log_the_server_has() -> None:
    one, two = colleagues()
    group_id = os.urandom(32)
    unknown = head_bytes()[:8] + os.urandom(32)
    description = group_info(group_id, 0, head=unknown)
    new = rooms.NewRoom(RoomKind.DIRECT, group_id, description, one.id, "", (rooms.Invitee(two.user.pk),))
    with pytest.raises(ConflictError):
        rooms.open_room(one.user, new, now=timezone.now())


def test_the_key_log_is_one_chain() -> None:
    colleagues()
    with rls_transaction(SYSTEM_CONTEXT):
        entries = list(ChatKeyTransparencyEntry.objects.order_by("sequence"))
    assert len(entries) >= 2
    for before, after in pairwise(entries):
        assert bytes(after.prev_entry_hash) == bytes(before.entry_hash)


def test_a_device_cannot_be_added_under_another_persons_name() -> None:
    one, two = colleagues()
    room = talk(one, rooms.Invitee(two.user.pk))
    impostor = Device(two.user)
    with pytest.raises((ConflictError, InvalidWireError)):
        room.commit(one, adds=[impostor])
    packages = [two.key_package(user_id=one.user.pk)]
    with pytest.raises(InvalidWireError):
        devices.add_key_packages(two.user, two.id, packages, None, now=timezone.now())


def test_taking_keys_leaves_a_reserve_and_never_uses_up_the_last_resort() -> None:
    one, two = colleagues()
    room = talk(one, rooms.Invitee(two.user.pk))
    now = timezone.now()
    devices.add_key_packages(two.user, two.id, [two.key_package() for _ in range(4)], two.key_package(), now=now)

    taken = [devices.claim_key_packages(one.user, room.room_id, two.user.pk, now=now)[0] for _ in range(4)]
    assert [item.is_last_resort for item in taken] == [False, False, True, True]
    with rls_transaction(SYSTEM_CONTEXT):
        left = DeviceKeyPackage.objects.filter(device=two.id, claimed_at__isnull=True)
        assert left.filter(is_last_resort=False).count() == 2
        assert left.filter(is_last_resort=True).count() == 1
    ((device, _),) = devices.list_own_devices(two.user, now=now)
    assert device.last_resort_used_at == now


def test_one_person_takes_at_most_five_keys_of_a_device_each_hour() -> None:
    one, two = colleagues()
    room = talk(one, rooms.Invitee(two.user.pk))
    now = timezone.now()
    devices.add_key_packages(two.user, two.id, [two.key_package() for _ in range(20)], None, now=now)
    for _ in range(CLAIMS_PER_HOUR):
        devices.claim_key_packages(one.user, room.room_id, two.user.pk, now=now)
    with pytest.raises(RateLimitError):
        devices.claim_key_packages(one.user, room.room_id, two.user.pk, now=now)


def test_a_key_package_cannot_outlast_thirty_days() -> None:
    one, _ = colleagues()
    with pytest.raises(InvalidWireError):
        devices.add_key_packages(one.user, one.id, [one.key_package(days=31)], None, now=timezone.now())


def test_five_devices_are_the_most_and_a_privileged_role_needs_a_passkey() -> None:
    mentor = staff(Role.MENTOR_SURVEY_COORDINATOR, new_school())
    for _ in range(5):
        fresh = Device(mentor)
        devices.enroll_device(mentor, devices.NewDevice(fresh.id, fresh.public_key, ""), now=timezone.now())
    sixth = Device(mentor)
    with pytest.raises(ConflictError):
        devices.enroll_device(mentor, devices.NewDevice(sixth.id, sixth.public_key, ""), now=timezone.now())

    administrator = Device(staff(Role.SYSTEM_ADMIN))
    with pytest.raises(ValidationError):
        devices.enroll_device(
            administrator.user,
            devices.NewDevice(administrator.id, administrator.public_key, ""),
            now=timezone.now(),
        )


def test_a_role_given_later_asks_the_same_of_a_device_that_is_already_there() -> None:
    one, two = colleagues()
    plain = device_of(two.user, has_passkey=False)
    room = talk(one, two)
    room.commit(two, leaf=1, adds=[plain])
    room.say(plain)
    now = timezone.now()
    devices.add_key_packages(two.user, plain.id, [plain.key_package() for _ in range(5)], None, now=now)
    elsewhere = talk(one, rooms.Invitee(two.user.pk))
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk=two.user.pk).update(is_staff=True)

    with pytest.raises(PermissionDeniedError, match="passkey"):
        room.say(plain)
    with pytest.raises(PermissionDeniedError, match="passkey"):
        room.commit(plain, leaf=2)
    with pytest.raises(ConflictError, match="passkey"):
        elsewhere.commit(one, adds=[plain])
    assert devices.claim_key_packages(one.user, elsewhere.room_id, two.user.pk, now=now) == []
    room.say(two)


def test_a_page_of_messages_ends_before_it_grows_too_large(monkeypatch: pytest.MonkeyPatch) -> None:
    one, two = colleagues()
    room = talk(one, two)
    sent = [room.say(one)[0] for _ in range(4)]
    size = len(bytes(sent[0].mls_wire_bytes))
    monkeypatch.setattr(chat_rules, "MAX_PAGE_BYTES", size * 2)

    def after(seq: int, limit: int = 50) -> tuple[list[uuid.UUID], bool]:
        page = messages.list_envelopes(one.user, room.room_id, after_seq=seq, limit=limit, now=timezone.now())
        return [item.id for item in page.items], page.has_more

    assert after(sent[0].room_seq - 1) == ([sent[0].id, sent[1].id], True)
    assert after(sent[1].room_seq) == ([sent[2].id, sent[3].id], False)
    assert after(sent[1].room_seq, limit=1) == ([sent[2].id], True)
    assert after(sent[3].room_seq) == ([], False)
    monkeypatch.setattr(chat_rules, "MAX_PAGE_BYTES", 1)
    assert after(sent[2].room_seq) == ([sent[3].id], False)


def test_opening_the_same_room_again_returns_it_and_a_title_is_readable_by_its_people() -> None:
    one, two = colleagues()
    room = talk(one, two, title="Term plans")
    assert rooms.get_room(two.user, room.room_id, now=timezone.now()).title == "Term plans"
    assert "Term plans" not in room.row().sealed_title
    assert [view.room.pk for view in rooms.list_rooms(two.user, now=timezone.now())] == [room.room_id]


def test_a_direct_room_is_between_two_people() -> None:
    one, two = colleagues()
    third = rooms.Invitee(staff(Role.MENTOR_SURVEY_COORDINATOR, new_school()).pk)
    with pytest.raises(ValidationError):
        talk(one, two, third, kind=RoomKind.DIRECT)

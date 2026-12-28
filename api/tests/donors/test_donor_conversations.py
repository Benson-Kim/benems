"""A donor's own people take part only in conversations about that donor, and only when staff let them in."""

from __future__ import annotations

from typing import Any

import pytest
from django.utils import timezone

from apps.donors.models import DonorPartner
from apps.donors.personal_data import DONOR_PARTNER
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser
from apps.messaging.domain.chat_rules import RoomKind
from apps.messaging.domain.errors import MemberRemovalRequiredError
from apps.messaging.models import ChatEnvelope, ChatRoom, ChatRoomParticipant
from apps.messaging.services.chat import people, reports, rooms
from apps.messaging.services.chat.rooms import Invitee
from apps.messaging.services.chat.upkeep import settle_rooms
from apps.platform.domain.errors import NotFoundError, PermissionDeniedError
from apps.platform.services.personal_data import registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.chat.support import Device, Talk, cleared, colleagues, device_of, end_access, talk
from tests.conftest import context_of, grant
from tests.donors.support import donor_person, new_donor
from tests.people import new_account, new_beneficiary, new_school, signed_in, staff
from tests.workspaces.support import committee, member

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.security_authz,
    pytest.mark.usefixtures("application_role", "one_transaction_for_several"),
]


def _liaison(donor: DonorPartner) -> AppUser:
    user = new_account("Liaison")
    grant(user, Role.US_BOARD_LIAISON, ScopeType.DONOR_PARTNER, scope_id=donor.pk, scope_ref=donor.partner_code)
    return user


def _in_conversation(donor: DonorPartner, *contacts: AppUser, title: str = "") -> tuple[Talk, Device, list[Device]]:
    opener, devices = device_of(_liaison(donor)), [device_of(one) for one in contacts]
    return talk(opener, *devices, kind=RoomKind.STAKEHOLDER, title=title), opener, devices


def test_two_people_of_one_donor_share_a_conversation_and_another_donor_stays_out() -> None:
    donor = new_donor()
    first, second, stranger = donor_person(donor), donor_person(donor), donor_person(new_donor("Another Example"))
    room, opener, devices = _in_conversation(donor, first, second)
    now = timezone.now()
    for device in devices:
        room.say(device)
        assert [view.room.pk for view in rooms.list_rooms(device.user, now=now)] == [room.room_id]
    with pytest.raises(PermissionDeniedError, match="no access that opens"):
        rooms.add_participant(opener.user, room.room_id, Invitee(stranger.pk), now=now)
    with pytest.raises(PermissionDeniedError, match="no access that opens"):
        talk(opener, Invitee(first.pk), Invitee(stranger.pk), kind=RoomKind.STAKEHOLDER)
    assert rooms.list_rooms(stranger, now=now) == []


@pytest.mark.parametrize("kind", [RoomKind.GRADUATE_SUPPORT, RoomKind.SAFEGUARDED_BENEFICIARY, RoomKind.COMMITTEE])
def test_a_donor_joins_no_conversation_about_anything_else(kind: RoomKind) -> None:
    contact, school = donor_person(new_donor()), new_school()
    about: dict[str, Any] = {} if kind is RoomKind.COMMITTEE else {"beneficiary_id": new_beneficiary(school).pk}
    if kind is RoomKind.GRADUATE_SUPPORT:
        opener, _ = colleagues(school)
    else:
        opener = device_of(cleared() if about else member(committee()))
    room = talk(opener, kind=kind, **about)
    with pytest.raises(PermissionDeniedError, match="no access that opens"):
        rooms.add_participant(opener.user, room.room_id, Invitee(contact.pk), now=timezone.now())
    with pytest.raises(PermissionDeniedError, match="no access that opens"):
        talk(opener, Invitee(contact.pk), kind=kind, **about)


@pytest.mark.parametrize("role", [Role.MENTOR_SURVEY_COORDINATOR, Role.LEADERSHIP_COORDINATOR])
def test_a_donor_is_in_no_conversation_of_staff(role: Role) -> None:
    opener = device_of(staff(role))
    with pytest.raises(PermissionDeniedError, match="no access that opens"):
        talk(opener, Invitee(donor_person(new_donor()).pk))


def test_a_donor_starts_nothing_looks_for_nobody_and_opens_no_report() -> None:
    donor = new_donor()
    contact, liaison = device_of(donor_person(donor)), _liaison(donor)
    now = timezone.now()
    for kind in (RoomKind.STAKEHOLDER, RoomKind.DIRECT):
        with pytest.raises(PermissionDeniedError, match="Only staff"):
            talk(contact, Invitee(liaison.pk), kind=kind)
    with pytest.raises(PermissionDeniedError, match="Only staff"):
        people.find_people(contact.user, "a", beneficiary_id=None, only_cleared=False, now=now)
    client = signed_in(contact.user)
    assert client.get("/api/v1/chat/rooms").status_code == 200
    assert client.get("/api/v1/chat/reports").status_code == 403
    with pytest.raises(PermissionDeniedError):
        reports.read_report(contact.user, donor.pk, now=now)


def test_a_conversation_says_whether_donors_can_be_in_it() -> None:
    donor = new_donor()
    contact = donor_person(donor)
    room, opener, _ = _in_conversation(donor, contact)
    direct = talk(opener, Invitee(contact.pk))
    between_staff = talk(*colleagues())
    assert [one.row().is_open_to_donors for one in (room, direct, between_staff)] == [True, True, False]
    shown = signed_in(opener.user).get(f"/api/v1/chat/rooms/{room.room_id}").json()
    assert shown["is_open_to_donors"] is True


@pytest.mark.parametrize("what_ends", ["access", "donor"])
def test_a_donor_whose_access_ends_is_out_and_taken_out_of_the_encryption(what_ends: str) -> None:
    donor = new_donor()
    contact = donor_person(donor)
    room, opener, _ = _in_conversation(donor, contact)
    room.say(opener)
    if what_ends == "access":
        end_access(contact)
    else:
        with rls_transaction(SYSTEM_CONTEXT):
            DonorPartner.objects.filter(pk=donor.pk).update(archived_at=timezone.now(), archive_reason="Closed")
        with pytest.raises(NotFoundError):
            rooms.get_room(contact, room.room_id, now=timezone.now())
    assert settle_rooms(timezone.now()) == (1, 0)
    with rls_transaction(context_of(contact)):
        assert not ChatRoom.objects.exists()
        assert not ChatEnvelope.objects.exists()
    with pytest.raises(MemberRemovalRequiredError) as refusal:
        room.say(opener)
    assert refusal.value.details["leaf_indexes"] == [1]
    room.commit(opener, removes=[1])
    room.say(opener)
    with pytest.raises(PermissionDeniedError):
        rooms.add_participant(opener.user, room.room_id, Invitee(contact.pk), now=timezone.now())


def test_a_donor_never_takes_over_a_conversation_staff_left() -> None:
    donor = new_donor()
    room, opener, _ = _in_conversation(donor, donor_person(donor))
    rooms.remove_participant(opener.user, room.room_id, opener.user.pk, now=timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        left = ChatRoomParticipant.objects.filter(room=room.room_id, left_at__isnull=True)
        assert [one.is_manager for one in left] == [False]


def test_the_title_of_a_conversation_goes_when_the_donor_is_erased() -> None:
    donor, other = new_donor(), new_donor("Another Example")
    room, _, _ = _in_conversation(donor, donor_person(donor), title="Example Foundation, spring")
    kept, _, _ = _in_conversation(other, donor_person(other), title="Another Example, spring")
    assert room.row().sealed_title
    with rls_transaction(SYSTEM_CONTEXT):
        subject = registry.load_subject(DONOR_PARTNER, donor.pk)
        assert subject is not None
        registry.erase(subject)
    assert room.row().sealed_title == ""
    assert kept.row().sealed_title

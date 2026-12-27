"""A donor's own people take part only in conversations about that donor, and only when staff let them in."""

from __future__ import annotations

import pytest
from django.utils import timezone

from apps.donors.models import DonorPartner
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser
from apps.messaging.domain.chat_rules import RoomKind
from apps.messaging.services.chat import people, rooms
from apps.messaging.services.chat.rooms import Invitee
from apps.platform.domain.errors import PermissionDeniedError
from tests.chat.support import colleagues, device_of, talk
from tests.conftest import grant
from tests.donors.support import donor_person, new_donor
from tests.people import new_account, new_beneficiary, new_school

pytestmark = [pytest.mark.django_db, pytest.mark.security_authz, pytest.mark.usefixtures("application_role")]


def _liaison(donor: DonorPartner) -> AppUser:
    user = new_account("Liaison")
    grant(user, Role.US_BOARD_LIAISON, ScopeType.DONOR_PARTNER, scope_id=donor.pk, scope_ref=donor.partner_code)
    return user


def test_a_donor_joins_only_conversations_about_itself() -> None:
    donor = new_donor()
    contact, stranger = donor_person(donor), donor_person(new_donor("Another Example"))
    opener = device_of(_liaison(donor))
    room = talk(opener, device_of(contact), kind=RoomKind.STAKEHOLDER)
    now = timezone.now()
    assert [view.room.pk for view in rooms.list_rooms(contact, now=now)] == [room.room_id]
    with pytest.raises(PermissionDeniedError, match="no access that opens"):
        rooms.add_participant(opener.user, room.room_id, Invitee(stranger.pk), now=now)
    assert rooms.list_rooms(stranger, now=now) == []


def test_a_donor_joins_no_conversation_of_staff_or_about_a_beneficiary() -> None:
    contact, school = donor_person(new_donor()), new_school()
    opener, colleague = colleagues(school)
    about = talk(opener, colleague, kind=RoomKind.GRADUATE_SUPPORT, beneficiary_id=new_beneficiary(school).pk)
    with pytest.raises(PermissionDeniedError, match="no access that opens"):
        rooms.add_participant(opener.user, about.room_id, Invitee(contact.pk), now=timezone.now())
    with pytest.raises(PermissionDeniedError, match="no access that opens"):
        talk(opener, Invitee(contact.pk))


def test_a_donor_neither_starts_a_conversation_nor_looks_for_people() -> None:
    donor = new_donor()
    contact, liaison = device_of(donor_person(donor)), _liaison(donor)
    with pytest.raises(PermissionDeniedError, match="Only staff"):
        talk(contact, Invitee(liaison.pk), kind=RoomKind.STAKEHOLDER)
    with pytest.raises(PermissionDeniedError, match="Only staff"):
        people.find_people(contact.user, "a", beneficiary_id=None, only_cleared=False, now=timezone.now())

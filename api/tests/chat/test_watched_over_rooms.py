"""When someone under eighteen may write, and who has to be watching."""

from __future__ import annotations

from datetime import date

import pytest
from django.utils import timezone

from apps.beneficiaries.domain.majority import MajorityStatus
from apps.beneficiaries.models import Beneficiary
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.messaging.domain.chat_rules import Capacity, MinorPolicy, RoomKind
from apps.messaging.domain.errors import MemberRemovalRequiredError, RoomFrozenError
from apps.messaging.models import SafeguardingChannelPolicy
from apps.messaging.services.chat import channel_policy, rooms
from apps.messaging.services.chat.rooms import Invitee
from apps.platform.domain.errors import ConflictError, PermissionDeniedError
from apps.platform.models import AuditEvent
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.chat.support import Device, Talk, cleared, device_of, end_access, grown_graduate, supervisor, talk
from tests.chat.test_reports import custodian
from tests.people import new_graduate, new_school, staff

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.security_authz,
    pytest.mark.usefixtures("application_role", "one_transaction_for_several"),
]
Status = SafeguardingChannelPolicy.Status


@pytest.fixture
def pair() -> tuple[AppUser, AppUser]:
    return custodian("First custodian"), custodian("Second custodian")


def allow_minors(pair: tuple[AppUser, AppUser], choice: MinorPolicy = MinorPolicy.TWO_ADULT_FRANKED) -> None:
    asked = channel_policy.propose_policy(pair[0], choice, "DPIA-12", now=timezone.now())
    channel_policy.decide_policy(pair[1], asked.pk, approve=True, now=timezone.now())


def young_graduate() -> tuple[Device, Beneficiary]:
    born = date(timezone.localdate().year - 16, 1, 1)
    user, row = new_graduate(new_school())
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=row.pk).update(date_of_birth=born, birth_year=born.year)
    return device_of(user), row


def watched(first: Device, second: Device, young: Device, row: Beneficiary) -> Talk:
    room = talk(
        first,
        supervisor(second.user),
        Invitee(young.user.pk, Capacity.BENEFICIARY),
        kind=RoomKind.SAFEGUARDED_BENEFICIARY,
        own_capacity=Capacity.SUPERVISOR,
        beneficiary_id=row.pk,
    )
    room.commit(first, adds=[second, young])
    return room


def test_someone_under_eighteen_is_kept_out_until_two_custodians_allow_it(pair: tuple[AppUser, AppUser]) -> None:
    young, row = young_graduate()
    first, second = device_of(cleared(pair)), device_of(cleared(pair))
    with pytest.raises(ConflictError):
        watched(first, second, young, row)

    asked = channel_policy.propose_policy(pair[0], MinorPolicy.TWO_ADULT_FRANKED, "DPIA-12", now=timezone.now())
    with pytest.raises(PermissionDeniedError):
        channel_policy.decide_policy(pair[0], asked.pk, approve=True, now=timezone.now())
    channel_policy.decide_policy(pair[1], asked.pk, approve=True, now=timezone.now())
    watched(first, second, young, row).say(young, "Hello")


@pytest.mark.parametrize("status", [MajorityStatus.VERIFIED_ELIGIBLE, MajorityStatus.COMPLETED])
def test_someone_of_age_counts_as_a_minor_until_they_answered_for_themselves(status: MajorityStatus) -> None:
    school = new_school()
    user, row = grown_graduate(school, status)
    opener = device_of(staff(Role.MENTOR_SURVEY_COORDINATOR, school))

    def start() -> Talk:
        person = Invitee(user.pk, Capacity.BENEFICIARY)
        return talk(opener, person, kind=RoomKind.GRADUATE_SUPPORT, beneficiary_id=row.pk)

    if status == MajorityStatus.COMPLETED:
        assert not start().row().is_frozen_pending_supervisor
    else:
        with pytest.raises(ConflictError, match="through their guardian"):
            start()


def test_every_change_in_a_safeguarded_room_is_marked_in_the_log(pair: tuple[AppUser, AppUser]) -> None:
    allow_minors(pair)
    young, row = young_graduate()
    first, second, third = (device_of(cleared(pair)) for _ in range(3))
    room = watched(first, second, young, row)
    now = timezone.now()
    rooms.rename_room(first.user, room.room_id, "Weekly check", now=now)
    rooms.add_participant(first.user, room.room_id, supervisor(third.user), now=now)
    rooms.remove_participant(third.user, room.room_id, third.user.pk, now=now)
    with rls_transaction(SYSTEM_CONTEXT):
        events = AuditEvent.objects.filter(resource_type=rooms.ROOM, resource_id=str(room.room_id))
        marks = {event.action: event.metadata.get("sensitivity") for event in events}
    names = ("open", "rename", "add_person", "leave", "change_devices")
    assert marks == {f"chat_room.{name}": "safeguarding" for name in names}


def test_one_adult_alone_with_a_minor_is_refused(pair: tuple[AppUser, AppUser]) -> None:
    allow_minors(pair)
    young, row = young_graduate()
    with pytest.raises(ConflictError):
        talk(
            device_of(cleared(pair)),
            Invitee(young.user.pk, Capacity.BENEFICIARY),
            kind=RoomKind.SAFEGUARDED_BENEFICIARY,
            own_capacity=Capacity.SUPERVISOR,
            beneficiary_id=row.pk,
        )


def test_someone_nobody_vetted_cannot_watch(pair: tuple[AppUser, AppUser]) -> None:
    allow_minors(pair)
    young, row = young_graduate()
    with pytest.raises(PermissionDeniedError):
        watched(device_of(cleared(pair)), device_of(custodian("Never appointed")), young, row)


def test_the_room_stops_when_one_of_the_two_adults_loses_their_access(pair: tuple[AppUser, AppUser]) -> None:
    allow_minors(pair)
    young, row = young_graduate()
    first, second = device_of(cleared(pair)), device_of(cleared(pair))
    room = watched(first, second, young, row)
    end_access(second.user)
    with pytest.raises(MemberRemovalRequiredError):
        room.say(young)
    room.commit(first, removes=[1])
    with pytest.raises(RoomFrozenError):
        room.say(young)
    assert room.row().is_frozen_pending_supervisor


def test_taking_the_permission_back_takes_minors_out(pair: tuple[AppUser, AppUser]) -> None:
    allow_minors(pair)
    young, row = young_graduate()
    first, second = device_of(cleared(pair)), device_of(cleared(pair))
    room = watched(first, second, young, row)
    allow_minors(pair, MinorPolicy.GUARDIAN_ONLY)
    with pytest.raises(MemberRemovalRequiredError) as refusal:
        room.say(first)
    assert refusal.value.details["leaf_indexes"] == [2]


def test_an_uncleared_role_cannot_open_a_safeguarded_room(pair: tuple[AppUser, AppUser]) -> None:
    _, row = young_graduate()
    with pytest.raises(PermissionDeniedError):
        talk(
            device_of(staff(Role.SYSTEM_ADMIN)),
            supervisor(cleared(pair)),
            kind=RoomKind.SAFEGUARDED_BENEFICIARY,
            beneficiary_id=row.pk,
        )

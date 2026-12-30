"""When someone under eighteen may write, and who has to be watching."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from django.db import DatabaseError, connection
from django.utils import timezone

from apps.beneficiaries.domain.majority import MajorityStatus
from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.records import GRADUATE_ROLES
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser
from apps.messaging.domain.chat_rules import Capacity, MinorPolicy, RoomKind
from apps.messaging.domain.errors import MemberRemovalRequiredError, RoomFrozenError
from apps.messaging.models import ChatRoom, ChatRoomParticipant, SafeguardingChannelPolicy
from apps.messaging.services.chat import access, channel_policy, devices, removals, rooms, upkeep
from apps.messaging.services.chat.removals import minors_among, settle, watching_supervisors
from apps.messaging.services.chat.rooms import Invitee
from apps.platform.domain.errors import ConflictError, PermissionDeniedError
from apps.platform.models import AuditEvent
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.platform.services.sensitive_reads import register_sensitive_read_guard
from apps.retention.services.grant_expiry import expire_grants
from tests.chat.support import (
    Device,
    Talk,
    cleared,
    colleagues,
    device_of,
    end_access,
    grown_graduate,
    hold_account,
    supervisor,
    talk,
)
from tests.chat.test_reports import custodian
from tests.conftest import grant, register_scope
from tests.people import expired, give, graduate_account, new_account, new_graduate, new_school, staff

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


def test_a_graduate_without_a_linked_record_counts_as_a_minor() -> None:
    school = new_school()
    opener = device_of(staff(Role.MENTOR_SURVEY_COORDINATOR, school))
    with pytest.raises(ConflictError, match=r"^Someone who is not confirmed as an adult yet takes part"):
        talk(opener, Invitee(graduate_account(school).pk))


@pytest.mark.parametrize(
    ("policy", "words"),
    [
        (MinorPolicy.TWO_ADULT_AUDITED, "writes in the conversations staff can read, not here"),
        (MinorPolicy.TWO_ADULT_FRANKED, "writes only where two vetted adults watch over the conversation"),
    ],
)
def test_the_refusal_names_what_is_possible_and_claims_no_age(
    pair: tuple[AppUser, AppUser], policy: MinorPolicy, words: str
) -> None:
    allow_minors(pair, policy)
    school = new_school()
    opener = device_of(staff(Role.MENTOR_SURVEY_COORDINATOR, school))
    with pytest.raises(ConflictError, match=f"^Someone who is not confirmed as an adult yet {words}"):
        talk(opener, Invitee(graduate_account(school).pk))


def test_another_role_does_not_make_an_adult_of_a_graduate_without_a_linked_record() -> None:
    partner = register_scope(ScopeType.DONOR_PARTNER, "Hillside Partners")

    def liaison(user: AppUser) -> AppUser:
        grant(user, Role.US_BOARD_LIAISON, ScopeType.DONOR_PARTNER, scope_id=partner.pk, scope_ref=partner.name)
        return user

    opener, colleague = (device_of(liaison(new_account(name))) for name in ("Opener", "Colleague"))
    person = Invitee(liaison(graduate_account()).pk)
    room = talk(opener, colleague, kind=RoomKind.STAKEHOLDER)
    with pytest.raises(ConflictError, match="through their guardian"):
        talk(opener, person, kind=RoomKind.STAKEHOLDER)
    with pytest.raises(ConflictError, match="through their guardian"):
        rooms.add_participant(opener.user, room.room_id, person, now=timezone.now())


def test_a_graduate_without_a_linked_record_does_not_watch_over_others(pair: tuple[AppUser, AppUser]) -> None:
    allow_minors(pair)
    young, row = young_graduate()
    first, second = device_of(cleared(pair)), device_of(cleared(pair))
    give(second.user, Role.GRADUATE, new_school())
    with pytest.raises(ConflictError, match="two vetted adults"):
        watched(first, second, young, row)


def test_the_database_lets_no_graduate_without_a_linked_record_into_a_room() -> None:
    if connection.vendor != "postgresql":
        pytest.skip("The rule is the database's own.")
    school = new_school()
    room = talk(*colleagues(school))
    with pytest.raises(DatabaseError, match="under eighteen"), rls_transaction(SYSTEM_CONTEXT):
        ChatRoomParticipant.objects.create(
            room_id=room.room_id,
            user=graduate_account(school),
            capacity=Capacity.MEMBER.value,
            via_scope_type=ScopeType.SCHOOL.value,
            via_scope_id=school.pk,
            added_by=room.opener.user,
            joined_at=timezone.now(),
        )


def with_a_grown_graduate() -> tuple[Talk, AppUser, Beneficiary]:
    school = new_school()
    user, row = grown_graduate(school)
    return talk(device_of(staff(Role.MENTOR_SURVEY_COORDINATOR, school)), device_of(user)), user, row


def test_a_graduate_whose_linked_record_says_they_are_of_age_takes_part_like_anyone() -> None:
    room, _, _ = with_a_grown_graduate()
    room.say(room.opener, "Hello")


@pytest.mark.parametrize("policy", [MinorPolicy.GUARDIAN_ONLY, MinorPolicy.TWO_ADULT_FRANKED])
def test_a_room_stops_when_a_graduates_record_is_unlinked(pair: tuple[AppUser, AppUser], policy: MinorPolicy) -> None:
    allow_minors(pair, policy)
    room, user, row = with_a_grown_graduate()
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=row.pk).update(user=None)
    assert upkeep.settle_rooms(timezone.now()) == (1, 0)
    with rls_transaction(SYSTEM_CONTEXT):
        has_left = ChatRoomParticipant.objects.get(room=room.room_id, user=user).left_at is not None
    assert has_left == (policy == MinorPolicy.GUARDIAN_ONLY)
    assert room.row().is_frozen_pending_supervisor != has_left
    with pytest.raises(MemberRemovalRequiredError if has_left else RoomFrozenError):
        room.say(room.opener)


@pytest.mark.parametrize(
    ("state", "is_minor"),
    [("now", True), ("expired", True), ("expired and closed", True), ("not yet", True), ("linked", False)],
)
@pytest.mark.parametrize("role", sorted(GRADUATE_ROLES))
def test_the_server_and_the_database_count_the_same_minors(role: Role, state: str, is_minor: bool) -> None:
    """Access that ran out or has not begun still says that this is a graduate, and nothing says they are of age."""
    school = new_school()
    begins = timezone.now() + timedelta(days=2)
    times: dict[str, dict[str, Any]] = {
        "expired": expired(),
        "expired and closed": expired(),
        "not yet": {"valid_from": begins, "valid_until": begins + timedelta(days=9)},
    }
    user = grown_graduate(school)[0] if state == "linked" else new_account()
    if (role, state) != (Role.GRADUATE, "linked"):
        give(user, role, school, **times.get(state, {}))
    if state == "expired and closed":
        assert expire_grants(now=timezone.now()).grants == 1
    give(user, Role.MENTOR_SURVEY_COORDINATOR, school)
    with rls_transaction(SYSTEM_CONTEXT):
        assert minors_among([user.pk], timezone.now()) == ({user.pk} if is_minor else set())
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT messaging_is_minor_account(%s)", [user.pk])
                assert cursor.fetchone() == (is_minor,)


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


def test_an_adult_who_can_read_on_no_device_does_not_watch(pair: tuple[AppUser, AppUser]) -> None:
    allow_minors(pair)
    young, row = young_graduate()
    first, second = device_of(cleared(pair)), cleared(pair)
    room = talk(
        first,
        supervisor(second),
        Invitee(young.user.pk, Capacity.BENEFICIARY),
        kind=RoomKind.SAFEGUARDED_BENEFICIARY,
        own_capacity=Capacity.SUPERVISOR,
        beneficiary_id=row.pk,
    )
    room.commit(first, adds=[young])
    assert room.row().is_frozen_pending_supervisor
    for sender in (first, young):
        with pytest.raises(RoomFrozenError):
            room.say(sender)

    room.commit(first, adds=[device_of(second)])
    assert not room.row().is_frozen_pending_supervisor
    room.say(young, "Hello")


def test_the_room_stops_when_an_adult_removes_their_last_device(pair: tuple[AppUser, AppUser]) -> None:
    allow_minors(pair)
    young, row = young_graduate()
    first, second = device_of(cleared(pair)), device_of(cleared(pair))
    room = watched(first, second, young, row)
    devices.revoke_device(second.user, second.id, now=timezone.now())
    room.commit(first, removes=[1])
    assert room.row().is_frozen_pending_supervisor
    with pytest.raises(RoomFrozenError):
        room.say(young)


@pytest.mark.parametrize("change", ["nothing", "device", "clearance", "account"])
def test_the_server_and_the_database_count_the_same_adults(pair: tuple[AppUser, AppUser], change: str) -> None:
    allow_minors(pair)
    young, row = young_graduate()
    first, second = device_of(cleared(pair)), device_of(cleared(pair))
    room = watched(first, second, young, row)
    if change == "device":
        devices.revoke_device(second.user, second.id, now=timezone.now())
    elif change == "clearance":
        end_access(second.user)
        give(second.user, Role.SYSTEM_ADMIN)
    elif change == "account":
        hold_account(second.user)
    with rls_transaction(SYSTEM_CONTEXT):
        found = watching_supervisors(ChatRoom.objects.get(pk=room.room_id), timezone.now())
        assert found == (2 if change == "nothing" else 1)
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT messaging_supervisor_count(%s)", [room.room_id])
                assert cursor.fetchone() == (found,)


def test_a_paused_room_takes_new_supervisors_one_at_a_time(pair: tuple[AppUser, AppUser]) -> None:
    allow_minors(pair)
    young, row = young_graduate()
    first, second, third, fourth = (device_of(cleared(pair)) for _ in range(4))
    lead = device_of(custodian("Case lead"))
    room = watched(first, second, young, row)
    now = timezone.now()
    rooms.add_participant(first.user, room.room_id, Invitee(lead.user.pk), now=now)
    room.commit(first, adds=[lead])
    for gone in (second, first):
        rooms.remove_participant(gone.user, room.room_id, gone.user.pk, now=now)
    room.commit(lead, leaf=3, removes=[0, 1])
    assert room.row().is_frozen_pending_supervisor

    rooms.add_participant(lead.user, room.room_id, supervisor(third.user), now=now)
    assert room.row().is_frozen_pending_supervisor
    rooms.add_participant(lead.user, room.room_id, supervisor(fourth.user), now=now)
    room.commit(lead, leaf=3, adds=[third, fourth])
    room.say(young, "Hello again")


def test_a_supervisor_is_the_first_to_take_over_a_room(pair: tuple[AppUser, AppUser]) -> None:
    allow_minors(pair)
    young, row = young_graduate()
    first, second, third = (device_of(cleared(pair)) for _ in range(3))
    lead = custodian("Case lead")
    room = watched(first, second, young, row)
    now = timezone.now()
    rooms.add_participant(first.user, room.room_id, Invitee(lead.pk), now=now)
    rooms.add_participant(first.user, room.room_id, supervisor(third.user), now=now)
    rooms.remove_participant(second.user, room.room_id, second.user.pk, now=now)
    rooms.remove_participant(first.user, room.room_id, first.user.pk, now=now)
    with rls_transaction(SYSTEM_CONTEXT):
        managers = ChatRoomParticipant.objects.filter(room=room.room_id, left_at__isnull=True, is_manager=True)
        assert [one.user_id for one in managers] == [third.user.pk]
        taken = AuditEvent.objects.get(action="chat_room.take_over")
    assert taken.metadata == {"user_id": str(third.user.pk), "sensitivity": "safeguarding"}


def test_a_young_person_whose_record_is_erased_leaves_the_room_and_still_counts(pair: tuple[AppUser, AppUser]) -> None:
    allow_minors(pair)
    young, row = young_graduate()
    first, second = device_of(cleared(pair)), device_of(cleared(pair))
    room = watched(first, second, young, row)
    end_access(second.user)
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=row.pk).update(user=None, date_of_birth=None, birth_year=None)
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT messaging_has_minor(%s)", [room.room_id])
                assert cursor.fetchone() == (True,)
        held = ChatRoom.objects.select_related("beneficiary").get(pk=room.room_id)
        settle(held, timezone.now())
        assert ChatRoomParticipant.objects.get(room=room.room_id, user=young.user).left_at is not None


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


def test_what_people_read_is_counted_before_anything_goes_into_the_audit_trail(
    pair: tuple[AppUser, AppUser], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Everyone waits for the audit trail, so its lock is the last one a request takes."""
    allow_minors(pair)
    young, row = young_graduate()
    first, second, third = (device_of(cleared(pair)) for _ in range(3))
    room = watched(first, second, young, row)
    steps: list[str] = []
    for module in (access, removals):
        monkeypatch.setattr(module, "record_audit_event", lambda **event: steps.append("audit"))
    previous = register_sensitive_read_guard(lambda read: steps.append("read"))
    try:
        end_access(second.user)
        rooms.add_participant(first.user, room.room_id, supervisor(third.user), now=timezone.now())
    finally:
        register_sensitive_read_guard(previous)
    assert steps == ["read", "audit", "audit"]

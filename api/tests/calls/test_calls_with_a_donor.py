"""A donor's own people are guests in the calls of conversations about that donor, and lead none."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.calls.domain.call_rules import CallRole, MeetingKind, ParticipantState
from apps.calls.models import CallSession
from apps.calls.services import calls, joining, moderation, recording, watching
from apps.donors.models import DonorPartner
from apps.donors.personal_data import DONOR_PARTNER
from apps.identity.models import AppUser, RoleGrant
from apps.platform.domain.errors import CompartmentRequiredError, ConflictError, NotFoundError, PermissionDeniedError
from apps.platform.records import ExpectedVersion
from apps.platform.services.personal_data import registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.calls.support import FakeMediaServer, Held, committed, held
from tests.chat.support import Device, end_access, talk
from tests.donors.support import donor_conversation, donor_person, new_donor

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.security_authz,
    pytest.mark.usefixtures("application_role", "one_transaction_for_several"),
]


def _donor_call(media: FakeMediaServer, donor: DonorPartner, topic: str = "") -> tuple[Held, Device, Device]:
    room, opener, (contact,) = donor_conversation(donor, donor_person(donor))
    return held(room, media, topic=topic), opener, contact


def test_a_donor_is_a_guest_in_the_calls_of_their_conversations(media: FakeMediaServer) -> None:
    call, opener, contact = _donor_call(media, new_donor())
    direct = held(talk(opener, contact), media)
    for one in (call, direct):
        one.connect(opener, contact)
        assert one.person(contact).call_role == CallRole.GUEST
        assert one.person(contact).state == ParticipantState.CONNECTED
    assert call.row().meeting_kind == MeetingKind.DONOR_BRIEFING


@pytest.mark.parametrize("days_ahead", [None, 1])
def test_a_donor_starts_and_plans_no_call(days_ahead: int | None, media: FakeMediaServer) -> None:
    donor = new_donor()
    room, _, (contact,) = donor_conversation(donor, donor_person(donor))
    now = timezone.now()
    planned = None if days_ahead is None else now + timedelta(days=days_ahead)
    new = calls.NewCall(uuid.uuid4(), room.room_id, contact.id, scheduled_for=planned)
    with pytest.raises(PermissionDeniedError, match="Only staff can start a call"):
        calls.open_call(contact.user, new, now=now)
    with rls_transaction(SYSTEM_CONTEXT):
        assert not CallSession.objects.exists()


def test_a_donor_moderates_and_records_nothing(media: FakeMediaServer) -> None:
    call, opener, contact = _donor_call(media, new_donor())
    call.connect(opener, contact)
    now, user = timezone.now(), contact.user
    other, own = call.person(opener).pk, call.person(contact).pk
    unchanged = call.row().version
    attempts: list[Callable[[], object]] = [
        lambda: moderation.admit(user, call.id, own, now=now),
        lambda: moderation.set_muted(user, call.id, other, True, now=now),
        lambda: moderation.mute_all(user, call.id, now=now),
        lambda: moderation.set_on_stage(user, call.id, own, True, now=now),
        lambda: moderation.set_co_host(user, call.id, own, True, now=now),
        lambda: moderation.kick(user, call.id, other, now=now),
        lambda: calls.change_call(user, call.id, {"is_locked": True}, ExpectedVersion(unchanged), now=now),
        lambda: calls.end_for_all(user, call.id, now=now),
    ]
    for attempt in attempts:
        with pytest.raises(PermissionDeniedError):
            attempt()
    with pytest.raises((ConflictError, PermissionDeniedError)):
        recording.agree_as_officer(user, call.id, now=now)
    with pytest.raises(ConflictError, match="Only a member of staff"):
        moderation.set_co_host(opener.user, call.id, own, True, now=now)
    assert call.row().version == unchanged
    assert call.row().is_active


def test_a_donor_never_becomes_the_host_of_a_call_staff_left(media: FakeMediaServer) -> None:
    call, opener, contact = _donor_call(media, new_donor())
    call.connect(opener, contact)
    with committed():
        joining.leave_call(opener.user, call.id, opener.id, now=timezone.now())
    watching.check_calls(timezone.now())
    assert call.person(contact).call_role == CallRole.GUEST


def _close(donor: DonorPartner) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        DonorPartner.objects.filter(pk=donor.pk).update(archived_at=timezone.now(), archive_reason="Closed")


def _run_out(user: AppUser) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(user=user).update(valid_until=timezone.now())


@pytest.mark.parametrize(
    ("what_ends", "refusal"),
    [("access", CompartmentRequiredError), ("time", CompartmentRequiredError), ("donor", NotFoundError)],
)
def test_a_donor_whose_access_ends_is_out_of_a_running_call(
    what_ends: str, refusal: type[Exception], media: FakeMediaServer
) -> None:
    donor = new_donor()
    call, opener, contact = _donor_call(media, donor)
    call.connect(opener, contact)
    if what_ends == "access":
        end_access(contact.user)
    elif what_ends == "time":
        _run_out(contact.user)
    else:
        _close(donor)
    with committed():
        watching.check_calls(timezone.now())
    assert call.person(contact).state == ParticipantState.EVICTED
    assert set(media.rooms[call.room]) == {f"{opener.user.pk}:{opener.id}"}
    assert media.said(call.room)["required_min_mls_epoch"] == call.talk.epoch + 1
    for attempt in (call.join, call.token):
        with pytest.raises(refusal):
            attempt(contact)


def test_a_call_shows_a_donor_only_the_people_of_the_conversation(media: FakeMediaServer) -> None:
    donor = new_donor()
    call, opener, contact = _donor_call(media, donor, topic="Spring report")
    call.connect(opener, contact)
    seen = calls.get_call(contact.user, call.id, now=timezone.now())
    assert set(seen.names) == {opener.user.pk, contact.user.pk}
    assert seen.topic == "Spring report"
    outsider, now = donor_person(new_donor("Another Example")), timezone.now()
    assert calls.list_calls(outsider, now=now) == []
    with pytest.raises(NotFoundError):
        calls.get_call(outsider, call.id, now=now)


def test_the_topics_of_calls_go_when_the_donor_is_erased(media: FakeMediaServer) -> None:
    donor = new_donor()
    over, opener, _ = _donor_call(media, donor, topic="Example Foundation, autumn")
    over.connect(opener)
    with committed():
        calls.end_for_all(opener.user, over.id, now=timezone.now())
    running = held(over.talk, media, topic="Example Foundation, spring")
    kept, _, _ = _donor_call(media, new_donor("Another Example"), topic="Another Example, spring")
    assert over.row().sealed_topic
    assert running.row().sealed_topic
    with rls_transaction(SYSTEM_CONTEXT):
        subject = registry.load_subject(DONOR_PARTNER, donor.pk)
        assert subject is not None
        registry.erase(subject)
    assert over.row().sealed_topic == ""
    assert running.row().sealed_topic == ""
    assert kept.row().sealed_topic

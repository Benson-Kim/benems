"""What the database itself refuses, and what each person can read of a call."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.calls.domain.call_rules import CallRole, ParticipantState
from apps.calls.models import CallParticipant, CallSession, JoinTokenIssue, RecordingConsent, WebhookReceipt
from apps.calls.services import moderation
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.platform.services.personal_data import registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.calls.support import (
    FakeMediaServer,
    Held,
    call_with_someone_under_age,
    committed,
    committee_call,
    plain_call,
    protected_call,
)
from tests.chat.support import colleagues, end_access
from tests.conftest import change_account, context_of
from tests.people import new_school
from tests.workspaces.support import refused_by_database

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.production_database,
    pytest.mark.usefixtures("application_role", "one_transaction_for_several"),
]


def _seen(user: AppUser, call: Held) -> set[uuid.UUID]:
    with rls_transaction(context_of(user)):
        return set(CallParticipant.objects.filter(call=call.id).values_list("user_id", flat=True))


def _as_system(change: Callable[[], object]) -> Callable[[], None]:
    def act() -> None:
        with rls_transaction(SYSTEM_CONTEXT):
            change()

    return act


def _session(call: Held, **fields: Any) -> Callable[[], None]:
    return _as_system(lambda: CallSession.objects.filter(pk=call.id).update(**fields))


def test_only_people_who_were_let_in_see_who_is_in_a_call(media: FakeMediaServer) -> None:
    call, (one, two, three) = committee_call(media, waiting_room=True)
    call.connect(one)
    call.join(two)
    everyone = {one.user.pk, two.user.pk}
    assert _seen(one.user, call) == everyone
    assert _seen(two.user, call) == {two.user.pk}
    assert _seen(three.user, call) == set()
    with committed():
        moderation.admit(one.user, call.id, call.person(two).pk, now=timezone.now())
    call.join(three)
    # Who waits shows only to those who can let them in.
    assert _seen(two.user, call) == everyone
    assert _seen(one.user, call) == {*everyone, three.user.pk}


def test_a_call_and_its_people_vanish_with_access(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.connect(one, two)
    stranger, _ = colleagues(new_school())
    assert _seen(stranger.user, call) == set()
    context = context_of(two.user)
    end_access(two.user)
    with rls_transaction(context):
        assert not CallParticipant.objects.exists()
        assert not CallSession.objects.exists()
    context = context_of(one.user)
    change_account(one.user, is_active=False)
    with rls_transaction(context):
        assert not CallParticipant.objects.exists()


def test_asking_who_was_let_in_does_not_go_in_circles(media: FakeMediaServer) -> None:
    call, one, _ = plain_call(media)
    call.connect(one)
    with rls_transaction(context_of(one.user)), connection.cursor() as cursor:
        cursor.execute("SELECT app_is_admitted_call_participant(%s)", [call.id])
        assert cursor.fetchone() == (True,)
        cursor.execute("SELECT app_is_admitted_call_participant(%s, 'waiting_room')", [call.id])
        assert cursor.fetchone() == (True,)
        cursor.execute("SELECT app_is_admitted_call_participant(%s)", [uuid.uuid4()])
        assert cursor.fetchone() == (False,)


def test_tokens_and_receipts_are_read_by_nobody(media: FakeMediaServer) -> None:
    call, one, _ = plain_call(media)
    call.connect(one)
    with rls_transaction(context_of(one.user)):
        assert not JoinTokenIssue.objects.exists()
        assert not WebhookReceipt.objects.exists()


def test_a_person_writes_nothing_by_themselves(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.connect(one, two)
    with rls_transaction(context_of(two.user)):
        assert CallSession.objects.filter(pk=call.id).update(is_locked=True) == 0
        assert CallParticipant.objects.filter(user=two.user).update(call_role="co_host") == 0


@pytest.mark.parametrize(("table", "field"), [(JoinTokenIssue, "token_jti_sha256"), (WebhookReceipt, "payload_sha256")])
def test_records_of_what_happened_cannot_change(table: Any, field: str, media: FakeMediaServer) -> None:
    call, one, _ = plain_call(media)
    call.connect(one)
    refused_by_database(_as_system(lambda: table.objects.update(**{field: "b" * 64})), "append-only")
    refused_by_database(_as_system(lambda: table.objects.all()._raw_delete("default")), "append-only")


def test_a_conversation_holds_one_open_call(media: FakeMediaServer) -> None:
    call, _, _ = plain_call(media)
    row = call.row()

    def again() -> None:
        row.pk, row.media_room_name = uuid.uuid4(), f"call-{uuid.uuid4()}"
        row.save(force_insert=True)

    with pytest.raises(IntegrityError, match="calls_session_one_active"), transaction.atomic():
        _as_system(again)()


@pytest.mark.parametrize(
    ("fields", "words"),
    [
        ({"encryption_mode": "board_governance_recorded"}, "fixed column"),
        ({"meeting_kind": "board_governance"}, "fixed column"),
        ({"recording_storage_key": "call_recordings/x"}, "calls_session_"),
        ({"safeguarding_pause_count": 3}, "every pause|pause_count"),
        ({"safeguarding_pause_total_seconds": 21}, "calls_session_pause_seconds"),
        ({"required_min_mls_epoch": -1}, "counts up|epoch"),
        ({"state": "scheduled"}, "did start"),
        ({"media_room_name": "weekly-check"}, "fixed column"),
    ],
)
def test_a_call_keeps_its_rules(fields: dict[str, Any], words: str, media: FakeMediaServer) -> None:
    call, _, _ = plain_call(media)
    refused_by_database(_session(call, **fields), words)


@pytest.mark.usefixtures("calls_with_minors")
def test_a_call_with_a_minor_needs_its_two_adults_in_the_database_too(
    media: FakeMediaServer, pair: tuple[AppUser, AppUser]
) -> None:
    held = protected_call(media, pair)
    held.call.connect(held.adults[0])
    refused_by_database(_session(held.call, state="live"), "two vetted adults")
    held.call.join(held.young)
    let_in = _as_system(
        lambda: CallParticipant.objects.filter(user=held.young.user).update(state=ParticipantState.ADMITTED.value)
    )
    refused_by_database(let_in, "two vetted adults")


@pytest.mark.parametrize("role", [None, Role.GRADUATE, Role.GRADUATE_FACILITATOR])
def test_someone_under_age_cannot_be_written_into_an_ordinary_call(role: Role | None, media: FakeMediaServer) -> None:
    call, young, _ = call_with_someone_under_age(media, role=role)
    let_in = _as_system(
        lambda: CallParticipant.objects.create(
            call_id=call.id,
            user=young.user,
            device_id=young.id,
            call_role=CallRole.PARTICIPANT.value,
            state=ParticipantState.ADMITTED.value,
        )
    )
    refused_by_database(let_in, "under eighteen")


def test_someone_taken_out_stays_out(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.connect(one, two)
    with committed():
        moderation.kick(one.user, call.id, call.person(two).pk, now=timezone.now())
    back = _as_system(lambda: CallParticipant.objects.filter(user=two.user).update(state="admitted"))
    refused_by_database(back, "stays out")


def test_a_token_is_short_and_names_the_present_keys(media: FakeMediaServer) -> None:
    call, one, _ = plain_call(media)
    call.join(one)
    person, now = call.person(one), timezone.now()

    def issue(**changes: Any) -> Callable[[], None]:
        fields = {
            "call_id": call.id,
            "participant": person,
            "mls_epoch": call.talk.epoch,
            "rejoin_seq": 0,
            "token_jti_sha256": "a" * 64,
            "grants_code": "listen",
            "nbf": now,
            "exp": now + timedelta(seconds=60),
            **changes,
        }
        return _as_system(lambda: JoinTokenIssue.objects.create(**fields))

    refused_by_database(issue(exp=now + timedelta(seconds=61)), "calls_token_short_lived")
    refused_by_database(issue(mls_epoch=call.talk.epoch + 1), "present keys")
    refused_by_database(issue(rejoin_seq=1), "present keys")
    refused_by_database(issue(grants_code="Someone's name"), "calls_token_grants_code")
    issue()()


def test_consent_is_only_for_a_recorded_meeting(media: FakeMediaServer) -> None:
    call, one, _ = plain_call(media)
    call.connect(one)
    answer = _as_system(
        lambda: RecordingConsent.objects.create(
            call_id=call.id,
            user=one.user,
            consent_action="GRANTED",
            policy_version_code="1",
            client_attestation_sha256="a" * 64,
        )
    )
    refused_by_database(answer, "meeting they are in")


def test_every_field_is_classified() -> None:
    assert registry.unclassified() == []

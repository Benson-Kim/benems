"""Recording is off unless the server allows it, two officers agree and everyone in the meeting does."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.calls.domain.call_rules import ConsentAction, MeetingKind, RecordingStatus
from apps.calls.models import CallSession
from apps.calls.services import calls, recording, watching
from apps.filestore.models import DiscardedObject
from apps.filestore.storage import object_storage
from apps.identity.models import RoleGrant
from apps.platform.domain.errors import ConflictError, PermissionDeniedError, ValidationError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.workspaces.domain.offices import GovernanceKind
from tests.calls.support import FakeMediaServer, Held, committed, committee_call
from tests.chat.support import Device
from tests.people import new_beneficiary, new_school
from tests.workspaces.support import Team, committee, refused_by_database, settled

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.security_authz,
    pytest.mark.usefixtures("application_role", "one_transaction_for_several"),
]


@pytest.fixture
def allowed(settings: Any) -> None:
    settings.ENABLE_GOVERNANCE_RECORDING = True


def _board() -> Team:
    team = Team(committee(governance_kind=GovernanceKind.BOARD))
    with rls_transaction(SYSTEM_CONTEXT):
        for grant in RoleGrant.objects.filter(user__in=[team.chair, team.secretary]):
            settled(grant)
    return team


def _answer(call: Held, device: Device, action: ConsentAction = ConsentAction.GRANTED) -> calls.CallView:
    with committed():
        return recording.answer(device.user, call.id, action, "recording-1", "a" * 64, now=timezone.now())


def _agree(call: Held, device: Device) -> calls.CallView:
    with committed():
        return recording.agree_as_officer(device.user, call.id, now=timezone.now())


def _meeting(media: FakeMediaServer) -> tuple[Held, list[Device]]:
    return committee_call(media, _board(), kind=MeetingKind.BOARD, is_recorded=True)


def _recorded(media: FakeMediaServer) -> tuple[Held, list[Device]]:
    call, devices = _meeting(media)
    call.connect(*devices)
    _agree(call, devices[0])
    _agree(call, devices[1])
    for device in devices:
        _answer(call, device)
    assert call.row().recording_status == RecordingStatus.RUNNING
    return call, devices


def test_no_meeting_is_recorded_while_the_server_does_not_allow_it(media: FakeMediaServer) -> None:
    with pytest.raises(ValidationError):
        _meeting(media)


def test_only_a_board_meeting_can_be(media: FakeMediaServer, allowed: None) -> None:
    with pytest.raises(ValidationError):
        committee_call(media, is_recorded=True)
    call, devices = committee_call(media, _board(), kind=MeetingKind.BOARD)
    call.connect(*devices)
    with pytest.raises(ConflictError, match="not recorded"):
        _agree(call, devices[0])


def test_it_starts_when_two_officers_and_everyone_agreed(media: FakeMediaServer, allowed: None) -> None:
    call, (chair, secretary, member) = _meeting(media)
    call.connect(chair, secretary, member)
    with pytest.raises(PermissionDeniedError):
        _agree(call, member)
    for _ in range(2):
        assert _agree(call, chair).officers_agreed == 1
    for device in (chair, secretary, member):
        _answer(call, device)
    assert media.times("start_recording") == 0
    _agree(call, secretary)
    row = call.row()
    assert row.recording_status == RecordingStatus.RUNNING
    assert row.recording_storage_key.startswith("call_recordings/")
    assert row.recording_job_id
    assert media.times("start_recording") == 1


def test_an_officer_of_a_few_days_does_not_agree_to_a_recording(media: FakeMediaServer, allowed: None) -> None:
    team = Team(committee(governance_kind=GovernanceKind.BOARD))
    call, devices = committee_call(media, team, kind=MeetingKind.BOARD, is_recorded=True)
    call.connect(*devices)
    with pytest.raises(PermissionDeniedError, match="seven days"):
        _agree(call, devices[0])


def test_whoever_takes_consent_back_ends_it_and_what_was_recorded_goes(media: FakeMediaServer, allowed: None) -> None:
    call, (_, _, member) = _recorded(media)
    key = call.row().recording_storage_key
    _answer(call, member, ConsentAction.WITHDRAWN)
    row = call.row()
    assert (row.recording_status, row.recording_storage_key) == (RecordingStatus.STOPPED, "")
    assert media.times("stop_recording") == 1
    with rls_transaction(SYSTEM_CONTEXT):
        gone = DiscardedObject.objects.get(key=key)
    assert gone.record_id == call.id
    _answer(call, member)
    assert call.row().recording_status == RecordingStatus.STOPPED


def test_nobody_connects_to_a_recorded_meeting_without_agreeing(media: FakeMediaServer, allowed: None) -> None:
    call, (chair, secretary, member) = _meeting(media)
    call.connect(chair, secretary)
    _agree(call, chair)
    _agree(call, secretary)
    _answer(call, chair)
    _answer(call, secretary)
    assert call.row().recording_status == RecordingStatus.RUNNING
    call.join(member)
    with pytest.raises(ConflictError, match="being recorded"):
        call.token(member)
    # Someone who still gets through ends the recording.
    call.arrive(member)
    assert call.row().recording_status == RecordingStatus.STOPPED


def test_consent_taken_back_before_the_recorder_answers_stops_it(media: FakeMediaServer, allowed: None) -> None:
    call, devices = _meeting(media)
    call.connect(*devices)
    for device in devices:
        _answer(call, device)
    _agree(call, devices[0])
    start = media.start_recording

    def change_mind(room: str, key: str) -> str:
        job = start(room, key)
        recording.answer(devices[2].user, call.id, ConsentAction.WITHDRAWN, "recording-1", "a" * 64, now=timezone.now())
        return job

    media.start_recording = change_mind  # type: ignore[method-assign]
    _agree(call, devices[1])
    assert call.row().recording_status == RecordingStatus.STOPPED
    assert media.times("stop_recording") == 1


def test_the_database_refuses_a_recording_nobody_agreed_to(media: FakeMediaServer, allowed: None) -> None:
    call, devices = _meeting(media)
    call.connect(*devices)

    def start() -> None:
        with rls_transaction(SYSTEM_CONTEXT):
            CallSession.objects.filter(pk=call.id).update(
                recording_status="starting", recording_storage_key="call_recordings/x"
            )

    refused_by_database(start, "two officers agree")


def test_a_recording_is_measured_and_kept_for_ninety_days(media: FakeMediaServer, allowed: None) -> None:
    call, (chair, *_) = _recorded(media)
    key = call.row().recording_storage_key
    stored = object_storage().put(key, [b"film"], "video/mp4")
    with committed():
        calls.end_for_all(chair.user, call.id, now=timezone.now())
    recording.finish_recordings(timezone.now())
    row = call.row()
    assert row.recording_sha256 == stored.sha256
    assert recording.finish_recordings(timezone.now() + timedelta(days=89)) == 0
    assert recording.finish_recordings(timezone.now() + timedelta(days=91)) == 1
    assert call.row().recording_storage_key == ""


def test_a_recording_that_did_not_stop_is_told_to_again(media: FakeMediaServer, allowed: None) -> None:
    call, devices = _recorded(media)
    media.broken = {"stop_recording"}
    _answer(call, devices[2], ConsentAction.WITHDRAWN)
    assert call.row().recording_job_id
    media.broken = set()
    for times in (2, 2):
        with committed():
            watching.check_calls(timezone.now())
        assert media.times("stop_recording") == times
    assert call.row().recording_job_id == ""


def test_nobody_we_support_enters_a_recorded_meeting(media: FakeMediaServer, allowed: None) -> None:
    call, (_, _, member) = _recorded(media)
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=new_beneficiary(new_school()).pk).update(user=member.user)
    with pytest.raises(ConflictError, match="cannot join"):
        call.token(member)
    with committed():
        watching.check_calls(timezone.now())
    assert call.row().recording_status == RecordingStatus.STOPPED


def test_the_watch_starts_a_recording_when_the_news_of_the_connections_was_lost(
    media: FakeMediaServer, allowed: None
) -> None:
    call, devices = _meeting(media)
    for device in devices:
        call.join(device)
        call.token(device)
        _answer(call, device)
    for officer in devices[:2]:
        _agree(call, officer)
    for device in devices:
        media.connect(call.room, f"{device.user.pk}:{device.id}")
    assert call.row().recording_status == RecordingStatus.OFF
    with committed():
        watching.check_calls(timezone.now())
    assert call.row().recording_status == RecordingStatus.RUNNING

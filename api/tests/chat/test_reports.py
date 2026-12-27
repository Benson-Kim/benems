"""Raising a concern: what proves it, what it holds, who may see it, and how it leaves for an authority."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import uuid
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.utils import timezone

from apps.documents.services.scanning import MARKER, ScannerUnavailableError
from apps.filestore.models import MAX_ATTEMPTS
from apps.filestore.responses import FileStoreUnavailableError
from apps.filestore.storage import CHUNK_BYTES, Area, area_of, object_storage
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser, RoleGrant
from apps.messaging.domain.chat_rules import Capacity, ReportStatus, RoomKind, ScanVerdict
from apps.messaging.domain.errors import ArchiveDeliveredError, DownloadUsedError, FrankingMismatchError
from apps.messaging.domain.franking import RevealedAttachment, commitment
from apps.messaging.models import (
    ChatAttachment,
    ChatReportEvidence,
    ChatSafeguardingReport,
    SafeguardingReferralExport,
    SafeguardingReferralRequest,
)
from apps.messaging.services.chat import access, attachments, evidence, referrals, reports, rooms, upkeep
from apps.messaging.services.chat.rooms import Invitee
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.models import AuditEvent
from apps.platform.services.paging import Page
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.platform.services.sensitive_reads import register_sensitive_read_guard
from apps.retention.models import LegalHold
from apps.retention.services.legal_holds import list_holds, release_hold, visible_placer_id
from apps.retention.services.people import lock_person
from tests.chat.support import Device, Talk, cleared, colleagues, device_of, end_access, grown_graduate, talk
from tests.conftest import context_of, grant
from tests.people import new_account, new_school, staff
from tests.workspaces.support import settled

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.security_authz,
    pytest.mark.usefixtures("application_role", "private_files", "one_transaction_for_several"),
]
PAGE = Page(offset=0, limit=50)


@contextmanager
def counted_reads() -> Iterator[list[str]]:
    """The records that were counted as read, in order."""
    steps: list[str] = []
    previous = register_sensitive_read_guard(lambda read: steps.extend(read.record_ids))
    try:
        yield steps
    finally:
        register_sensitive_read_guard(previous)


def custodian(name: str = "Custodian") -> AppUser:
    person = new_account(name)
    settled(grant(person, Role.SYSTEM_ADMIN, has_safeguarding_grant=True))
    return person


def reported(room: Talk, device: Device, text: str = "Meet me alone", **files: object) -> reports.NewReport:
    _, revealed = room.say(device, text, **files)  # type: ignore[arg-type]
    return reports.NewReport(uuid.uuid4(), "This worried me.", room.room_id, revealed)


def send_file(room: Talk, device: Device, data: bytes) -> RevealedAttachment:
    key, nonce = os.urandom(32), os.urandom(12)
    stored = AESGCM(key).encrypt(nonce, data, None)
    row = attachments.register_attachment(
        device.user, room.room_id, len(stored), hashlib.sha256(stored).hexdigest(), now=timezone.now()
    )
    attachments.receive_bytes(device.user, row.pk, io.BytesIO(stored), len(stored))
    return RevealedAttachment(
        row.pk,
        hashlib.sha256(data).hexdigest(),
        hashlib.sha256(stored).hexdigest(),
        base64.b64encode(key).decode(),
        base64.b64encode(nonce).decode(),
    )


def work(step: Callable[..., bool], **parts: object) -> None:
    while step(timezone.now(), **parts):
        pass


def test_a_proven_report_holds_everyone_it_is_about_and_names_nobody_in_the_log() -> None:
    one, two = colleagues()
    room = talk(one, two)
    new = reported(room, two)
    report = reports.submit_report(one.user, new, now=timezone.now())

    assert report.franking_verified
    assert reports.submit_report(one.user, new, now=timezone.now()).pk == report.pk
    with rls_transaction(SYSTEM_CONTEXT):
        holds = LegalHold.objects.filter(hold_origin="safeguarding")
        assert {(hold.subject_kind, hold.subject_id) for hold in holds} == {
            ("chat_room", room.room_id),
            ("user", two.user.pk),
        }
        assert not any(str(report.pk) in f"{hold.hold_scope_key}{hold.reason}" for hold in holds)
        event = AuditEvent.objects.get(resource_type=reports.REPORT)
        assert event.actor_id is None
        assert event.metadata == {"sensitivity": "safeguarding"}
        assert "Meet me alone" not in report.sealed_transcript


@pytest.mark.parametrize("what", ["text", "sender", "device", "epoch", "key", "files"])
def test_a_report_that_differs_from_the_message_in_anything_is_refused(what: str) -> None:
    one, two = colleagues()
    room = talk(one, two)
    room.say(one)
    new = reported(room, two)
    assert new.revealed is not None
    payload = new.revealed.payload
    changed = {
        "text": lambda: replace(payload, text="Something else"),
        "sender": lambda: replace(payload, sender_user_id=one.user.pk),
        "device": lambda: replace(payload, sender_device_id=one.id),
        "epoch": lambda: replace(payload, epoch=payload.epoch + 1),
        "files": lambda: replace(payload, attachments=(RevealedAttachment(uuid.uuid4(), "0" * 64, "0" * 64, "", ""),)),
        "key": lambda: payload,
    }[what]()
    key = os.urandom(32) if what == "key" else new.revealed.franking_key
    forged = replace(new, revealed=replace(new.revealed, payload=changed, franking_key=key))
    with pytest.raises((FrankingMismatchError, ValidationError)):
        reports.submit_report(one.user, forged, now=timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        assert not ChatSafeguardingReport.objects.exists()
        assert not LegalHold.objects.exists()


def test_a_message_moved_to_other_files_or_another_moment_no_longer_matches_the_servers_tag() -> None:
    one, two = colleagues()
    room = talk(one, two)
    envelope, revealed = room.say(two)
    reports.check_proofs(envelope, revealed)
    for name, value in {
        "server_created_at": envelope.server_created_at + timedelta(seconds=1),
        "room_id": uuid.uuid4(),
        "server_franking_key_id": 99,
    }.items():
        kept = getattr(envelope, name)
        setattr(envelope, name, value)
        with pytest.raises(FrankingMismatchError):
            reports.check_proofs(envelope, revealed)
        setattr(envelope, name, kept)


def test_a_message_cannot_be_tied_to_files_it_did_not_carry() -> None:
    one, two = colleagues()
    room = talk(one, two)
    own, others = send_file(room, two, b"Sent with it"), send_file(room, one, b"Someone else's")
    with pytest.raises(ValidationError):
        room.say(two, files=(others,))
    spare = send_file(room, two, b"Never sent")
    envelope, revealed = room.say(two, files=(own,))
    reports.check_proofs(envelope, revealed)

    # As if the stored row and the reporter agreed on another file: the server's own tag still tells.
    envelope.linked_attachment_ids = [spare.attachment_id]
    swapped = replace(revealed.payload, attachments=(spare,))
    envelope.franking_commitment = commitment(revealed.franking_key, swapped)
    with pytest.raises(FrankingMismatchError):
        reports.check_proofs(envelope, replace(revealed, payload=swapped))


def test_the_person_a_case_is_about_neither_sees_nor_ends_its_holds() -> None:
    school = new_school()
    graduate, row = grown_graduate(school)
    accused, reader = cleared(), cleared()
    room = talk(
        device_of(accused),
        Invitee(graduate.pk, Capacity.BENEFICIARY),
        kind=RoomKind.SAFEGUARDED_BENEFICIARY,
        beneficiary_id=row.pk,
    )
    new = reports.NewReport(uuid.uuid4(), "A concern.", room.room_id, reported_user_id=accused.pk)
    reports.submit_report(graduate, new, now=timezone.now())

    now = timezone.now()
    held = {hold.subject_kind: hold for hold in list_holds(reader, PAGE, now=now).items}
    assert set(held) == {"chat_room", "user", "beneficiary"}
    assert list_holds(accused, PAGE, now=now).items == []
    for hold in held.values():
        with pytest.raises(NotFoundError):
            release_hold(accused, hold.pk, now=now)
        assert visible_placer_id(reader, hold) is None
    release_hold(reader, held["beneficiary"].pk, now=now)


def test_a_concern_without_proof_is_taken_in_and_says_so() -> None:
    one, two = colleagues()
    room = talk(one, two)
    new = reports.NewReport(uuid.uuid4(), "He called me at night.", room.room_id, reported_user_id=two.user.pk)
    report = reports.submit_report(one.user, new, now=timezone.now())
    assert not report.franking_verified
    assert report.reported_sender_id == two.user.pk
    with pytest.raises(ValidationError):
        reports.submit_report(one.user, reports.NewReport(uuid.uuid4(), "  "), now=timezone.now())


def test_only_cleared_custodians_see_a_report_and_never_the_person_it_is_about() -> None:
    accused, reader = custodian("Accused focal point"), custodian("Other focal point")
    uncleared = staff(Role.SYSTEM_ADMIN)
    room = talk(device_of(uncleared), device_of(accused))
    new = reports.NewReport(uuid.uuid4(), "A concern.", room.room_id, reported_user_id=accused.pk)
    report = reports.submit_report(uncleared, new, now=timezone.now())

    assert reports.read_report(reader, report.pk, now=timezone.now()).notes == "A concern."
    with pytest.raises(NotFoundError):
        reports.read_report(accused, report.pk, now=timezone.now())
    listed = reports.list_reports(accused, status=None, cursor=None, limit=10, now=timezone.now())
    assert not listed.items
    with pytest.raises(PermissionDeniedError):
        reports.read_report(uncleared, report.pk, now=timezone.now())


def test_a_concern_that_names_nobody_is_kept_from_everyone_who_was_in_the_room() -> None:
    school = new_school()
    graduate, row = grown_graduate(school)
    inside, outside, gone = cleared(), cleared(), custodian("Was in the room")
    room = talk(
        device_of(inside),
        Invitee(graduate.pk, Capacity.BENEFICIARY),
        Invitee(gone.pk),
        kind=RoomKind.SAFEGUARDED_BENEFICIARY,
        beneficiary_id=row.pk,
    )
    now = timezone.now()
    rooms.remove_participant(gone, room.room_id, gone.pk, now=now)
    report = reports.submit_report(graduate, reports.NewReport(uuid.uuid4(), "A concern.", room.room_id), now=now)

    assert reports.read_report(outside, report.pk, now=now).notes == "A concern."
    for person in (inside, gone):
        with pytest.raises(NotFoundError):
            reports.read_report(person, report.pk, now=now)
        with pytest.raises(NotFoundError):
            referrals.propose_referral(person, report.pk, "Children's office", now=now)
        assert not reports.list_reports(person, status=None, cursor=None, limit=10, now=now).items
        assert list_holds(person, PAGE, now=now).items == []
        with rls_transaction(context_of(person)):
            assert not ChatSafeguardingReport.objects.exists()
    with rls_transaction(context_of(outside)):
        assert ChatSafeguardingReport.objects.count() == 1


@pytest.mark.parametrize("is_busy", [False, True])
def test_someone_let_in_after_a_concern_was_raised_can_still_read_it(is_busy: bool) -> None:
    """Also when they were asked in first and the room was busy with the concern."""
    school = new_school()
    graduate, row = grown_graduate(school)
    inside, late = cleared(), custodian("Let in afterwards")
    room = talk(
        device_of(inside),
        Invitee(graduate.pk, Capacity.BENEFICIARY),
        kind=RoomKind.SAFEGUARDED_BENEFICIARY,
        beneficiary_id=row.pk,
    )
    asked_before = timezone.now()
    now = timezone.now()
    report = reports.submit_report(graduate, reports.NewReport(uuid.uuid4(), "A concern.", room.room_id), now=now)
    asked = asked_before if is_busy else now + timedelta(seconds=1)
    rooms.add_participant(inside, room.room_id, Invitee(late.pk), now=asked)
    after = now + timedelta(seconds=2)

    assert reports.read_report(late, report.pk, now=after).notes == "A concern."
    with rls_transaction(context_of(late)):
        assert ChatSafeguardingReport.objects.count() == 1
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(role=Role.SYSTEM_ADMIN.value).exclude(user=late).update(revoked_at=after)
    assert reports.has_custodian(report, after)


def test_a_concern_outside_a_conversation_is_kept_from_the_custodian_it_names() -> None:
    accused, reader, reporter = custodian("Accused"), custodian("Reader"), colleagues()[0].user
    now = timezone.now()
    offered = reports.custodians_to_name(reporter, now=now)
    assert {accused.pk, reader.pk} <= {user_id for user_id, _ in offered}
    assert accused.pk not in {user_id for user_id, _ in reports.custodians_to_name(accused, now=now)}

    report = reports.submit_report(
        reporter, reports.NewReport(uuid.uuid4(), "A concern.", reported_user_id=accused.pk), now=now
    )
    assert reports.read_report(reader, report.pk, now=now).notes == "A concern."
    with pytest.raises(NotFoundError):
        reports.read_report(accused, report.pk, now=now)
    assert not reports.list_reports(accused, status=None, cursor=None, limit=10, now=now).items
    assert list_holds(accused, PAGE, now=now).items == []
    with rls_transaction(context_of(accused)):
        assert not ChatSafeguardingReport.objects.exists()
    with rls_transaction(context_of(reader)):
        assert ChatSafeguardingReport.objects.count() == 1


def test_a_concern_about_a_conversation_can_name_a_custodian_who_was_never_in_it() -> None:
    one, two = colleagues()
    accused = custodian("Accused")
    new = reports.NewReport(uuid.uuid4(), "A concern.", talk(one, two).room_id, reported_user_id=accused.pk)
    report = reports.submit_report(one.user, new, now=timezone.now())
    with pytest.raises(NotFoundError):
        reports.read_report(accused, report.pk, now=timezone.now())


def test_a_concern_names_nobody_who_neither_shares_the_conversation_nor_handles_reports() -> None:
    one, two = colleagues()
    school_only = staff(Role.SAFEGUARDING_FOCAL_POINT, new_school())
    for stranger in (two.user, school_only):
        with pytest.raises(ValidationError):
            reports.submit_report(
                one.user,
                reports.NewReport(uuid.uuid4(), "A concern.", reported_user_id=stranger.pk),
                now=timezone.now(),
            )


def test_someone_cleared_for_one_school_only_does_not_count_as_able_to_handle_a_report(
    caplog: pytest.LogCaptureFixture,
) -> None:
    school = new_school()
    one, _ = colleagues(school)
    focal_point = staff(Role.SAFEGUARDING_FOCAL_POINT, school)
    now = timezone.now()
    report = reports.submit_report(one.user, reports.NewReport(uuid.uuid4(), "A concern."), now=now)
    with pytest.raises(PermissionDeniedError):
        reports.read_report(focal_point, report.pk, now=now)
    assert not reports.has_custodian(report, now)
    assert warned_of(caplog) == 1


def warned_of(caplog: pytest.LogCaptureFixture) -> int:
    events = [record for record in caplog.records if getattr(record, "event", "") == "chat_report_without_reader"]
    return events[-1].__dict__["reports"] if events else 0


def test_the_regular_work_warns_once_an_open_report_loses_the_last_person_who_could_handle_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    reader, reporter = custodian(), colleagues()[0].user
    now = timezone.now()
    report = reports.submit_report(reporter, reports.NewReport(uuid.uuid4(), "A concern."), now=now)
    assert reports.has_custodian(report, now)
    assert upkeep.tend_chat(now)[0]["reports_nobody_can_handle"] == 0
    assert warned_of(caplog) == 0

    end_access(reader)
    done, failed = upkeep.tend_chat(timezone.now())
    assert (done["reports_nobody_can_handle"], failed) == (1, 0)
    assert warned_of(caplog) == 1

    successor = custodian("Successor")
    reports.move_report(successor, report.pk, ReportStatus.CLOSED, "Nothing further.", now=timezone.now())
    end_access(successor)
    assert reports.count_unread(timezone.now()) == 0


def test_a_reporter_is_told_when_nobody_outside_the_room_could_read_the_report() -> None:
    school = new_school()
    graduate, row = grown_graduate(school)
    inside = custodian("The only one cleared")
    room = talk(
        device_of(inside),
        Invitee(graduate.pk, Capacity.BENEFICIARY),
        kind=RoomKind.SAFEGUARDED_BENEFICIARY,
        beneficiary_id=row.pk,
    )
    now = timezone.now()
    report = reports.submit_report(graduate, reports.NewReport(uuid.uuid4(), "A concern.", room.room_id), now=now)
    assert not reports.has_custodian(report, now)
    custodian("Someone from outside")
    assert reports.has_custodian(report, now)


def test_closing_a_report_needs_an_outcome_and_keeps_the_holds() -> None:
    one, two = colleagues()
    report = reports.submit_report(one.user, reported(talk(one, two), two), now=timezone.now())
    reader = custodian()
    with pytest.raises(ValidationError):
        reports.move_report(reader, report.pk, ReportStatus.CLOSED, "", now=timezone.now())
    view = reports.move_report(reader, report.pk, ReportStatus.CLOSED, "Referred to the school.", now=timezone.now())
    assert (view.report.status, view.outcome) == ("closed", "Referred to the school.")
    with rls_transaction(SYSTEM_CONTEXT):
        assert LegalHold.objects.filter(released_at__isnull=True).count() == 2


@pytest.mark.parametrize(
    ("data", "verdict"), [(b"A harmless note", ScanVerdict.CLEAN), (b"x" + MARKER, ScanVerdict.INFECTED)]
)
def test_a_reported_file_is_checked_and_kept_apart(
    data: bytes, verdict: ScanVerdict, monkeypatch: pytest.MonkeyPatch
) -> None:
    one, two = colleagues()
    room = talk(one, two)
    file = send_file(room, two, data)
    report = reports.submit_report(one.user, reported(room, two, files=(file,)), now=timezone.now())
    work(evidence.process_next)

    with rls_transaction(SYSTEM_CONTEXT):
        kept = ChatReportEvidence.objects.get(report=report)
    assert kept.verdict == verdict
    assert area_of(kept.output_key) == Area.SAFEGUARDING_EVIDENCE
    with object_storage().open(kept.output_key) as stored:
        assert stored.read(CHUNK_BYTES) == data

    reader = custodian()
    if verdict == ScanVerdict.CLEAN:
        with counted_reads() as steps:
            monkeypatch.setattr(access, "record_audit_event", lambda **event: steps.append("audit"))
            assert evidence.open_evidence(reader, report.pk, kept.pk, now=timezone.now()).pk == kept.pk
        assert steps == [str(report.pk), "audit"]
    else:
        with pytest.raises(ConflictError):
            evidence.open_evidence(reader, report.pk, kept.pk, now=timezone.now())


def test_looking_at_the_referrals_of_a_report_counts_as_reading_it() -> None:
    one, two = colleagues()
    report = reports.submit_report(one.user, reported(talk(one, two), two), now=timezone.now())
    with counted_reads() as steps:
        assert referrals.list_referrals(custodian(), report.pk, now=timezone.now()) == []
    assert steps == [str(report.pk)]


class DownScanner:
    def scan(self, stream: object) -> object:
        raise ScannerUnavailableError


def test_a_report_waits_for_the_scanner_for_as_long_as_it_takes() -> None:
    one, two = colleagues()
    room = talk(one, two)
    file = send_file(room, two, b"A harmless note")
    report = reports.submit_report(one.user, reported(room, two, files=(file,)), now=timezone.now())
    at = timezone.now()
    for days in range(4):
        evidence.process_next(at + timedelta(days=days), scanner=DownScanner())  # type: ignore[arg-type]
    with rls_transaction(SYSTEM_CONTEXT):
        waiting = ChatReportEvidence.objects.get(report=report)
        assert waiting.verdict == ScanVerdict.PENDING
        assert waiting.status not in {ChatReportEvidence.GIVEN_UP, "done"}
    evidence.process_next(at + timedelta(days=30))
    with rls_transaction(SYSTEM_CONTEXT):
        assert ChatReportEvidence.objects.get(report=report).verdict == ScanVerdict.CLEAN


def test_a_file_that_was_exchanged_in_storage_is_marked_and_not_kept() -> None:
    one, two = colleagues()
    room = talk(one, two)
    file = send_file(room, two, b"A harmless note")
    report = reports.submit_report(one.user, reported(room, two, files=(file,)), now=timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        key = ChatAttachment.objects.get(pk=file.attachment_id).object_key
    object_storage().delete(key)
    object_storage().put(key, iter([os.urandom(31)]), "application/octet-stream")
    work(evidence.process_next)
    with rls_transaction(SYSTEM_CONTEXT):
        kept = ChatReportEvidence.objects.get(report=report)
        assert (kept.verdict, kept.size) == (ScanVerdict.MISMATCH, None)


def test_a_file_the_worker_never_gets_through_is_said_to_be_unchecked_and_holds_no_referral_back() -> None:
    one, two = colleagues()
    room = talk(one, two)
    file = send_file(room, two, b"A harmless note")
    report = reports.submit_report(one.user, reported(room, two, files=(file,)), now=timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        ChatReportEvidence.objects.filter(report=report).update(attempts=MAX_ATTEMPTS)
    work(evidence.process_next)
    with rls_transaction(SYSTEM_CONTEXT):
        kept = ChatReportEvidence.objects.get(report=report)
    assert (kept.verdict, kept.output_key) == (ScanVerdict.UNCHECKED, "")

    first, second = custodian("First"), custodian("Second")
    asked = referrals.propose_referral(first, report.pk, "Children's department", now=timezone.now())
    referrals.decide_referral(second, asked.pk, approve=True, now=timezone.now())
    work(referrals.process_next, signer=TestSigner())
    with rls_transaction(SYSTEM_CONTEXT):
        assert SafeguardingReferralExport.objects.filter(request=asked).exists()


def test_two_custodians_may_hand_a_case_over_before_its_files_were_scanned() -> None:
    one, two = colleagues()
    room = talk(one, two)
    file = send_file(room, two, b"A harmless note")
    report = reports.submit_report(one.user, reported(room, two, files=(file,)), now=timezone.now())
    first, second = custodian("First"), custodian("Second")
    for takes_unscanned in (False, True):
        asked = referrals.propose_referral(
            first, report.pk, "Children's department", takes_unscanned_files=takes_unscanned, now=timezone.now()
        )
        referrals.decide_referral(second, asked.pk, approve=True, now=timezone.now())
        referrals.process_next(timezone.now(), signer=TestSigner())
        with rls_transaction(SYSTEM_CONTEXT):
            export = SafeguardingReferralExport.objects.filter(request=asked).first()
        assert (export is not None) == takes_unscanned
    assert export is not None
    with zipfile.ZipFile(io.BytesIO(bytes_of(export))) as archive:
        assert archive.read(f"unscanned-files/{file.attachment_id}.bin") == b"A harmless note"
        assert json.loads(archive.read("manifest.json"))["files"][0]["verdict"] == "not_scanned"


@pytest.mark.parametrize(("replacement", "verdict"), [(None, ScanVerdict.MISSING), (b"x" * 31, ScanVerdict.MISMATCH)])
def test_an_archive_made_before_the_scan_says_which_file_it_lacks_and_why(
    replacement: bytes | None, verdict: ScanVerdict
) -> None:
    one, two = colleagues()
    room = talk(one, two)
    lost, kept = send_file(room, two, b"A harmless note"), send_file(room, two, b"Another note")
    report = reports.submit_report(one.user, reported(room, two, files=(lost, kept)), now=timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        key = ChatAttachment.objects.get(pk=lost.attachment_id).object_key
    object_storage().delete(key)
    if replacement is not None:
        object_storage().put(key, iter([replacement]), "application/octet-stream")
    first, second = custodian("First"), custodian("Second")
    asked = referrals.propose_referral(
        first, report.pk, "Children's department", takes_unscanned_files=True, now=timezone.now()
    )
    referrals.decide_referral(second, asked.pk, approve=True, now=timezone.now())
    referrals.process_next(timezone.now(), signer=TestSigner())
    with rls_transaction(SYSTEM_CONTEXT):
        export = SafeguardingReferralExport.objects.get(request=asked)
    with zipfile.ZipFile(io.BytesIO(bytes_of(export))) as archive:
        listed = {item["sha256"]: item for item in json.loads(archive.read("manifest.json"))["files"]}
        names = {name for name in archive.namelist() if not name.startswith("manifest.")}
    there = f"unscanned-files/{kept.attachment_id}.bin"
    assert (listed[lost.plaintext_sha256]["name"], listed[lost.plaintext_sha256]["verdict"]) == (None, verdict)
    assert (listed[kept.plaintext_sha256]["name"], listed[kept.plaintext_sha256]["verdict"]) == (there, "not_scanned")
    assert names == {there}


def bytes_of(export: SafeguardingReferralExport) -> bytes:
    with object_storage().open(export.object_key) as stored:
        return stored.read(10_000_000)


class TestSigner:
    __test__ = False
    key_id = "test-signing-key"

    def sign(self, manifest: bytes) -> bytes:
        return hashlib.sha256(b"signed" + manifest).digest()


def test_two_custodians_agree_a_referral_and_its_archive_is_delivered_once() -> None:
    one, two = colleagues()
    room = talk(one, two)
    file = send_file(room, two, b"A harmless note")
    report = reports.submit_report(one.user, reported(room, two, files=(file,)), now=timezone.now())
    work(evidence.process_next)
    first, second = custodian("First"), custodian("Second")
    asked = referrals.propose_referral(first, report.pk, "Children's department", now=timezone.now())
    with pytest.raises(PermissionDeniedError):
        referrals.decide_referral(first, asked.pk, approve=True, now=timezone.now())
    referrals.decide_referral(second, asked.pk, approve=True, now=timezone.now())
    work(referrals.process_next, signer=TestSigner())

    with rls_transaction(SYSTEM_CONTEXT):
        export = SafeguardingReferralExport.objects.get(request=asked)
        assert SafeguardingReferralRequest.objects.get(pk=asked.pk).status == SafeguardingReferralRequest.READY
    data = bytes_of(export)
    assert hashlib.sha256(data).hexdigest() == export.archive_sha256
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        manifest = archive.read("manifest.json")
        assert archive.read("manifest.sig") == TestSigner().sign(manifest)
        said = json.loads(manifest)
        assert said["message"]["text"] == "Meet me alone"
        assert archive.read(said["files"][0]["name"]) == b"A harmless note"

    now, session = timezone.now(), "s" * 64
    with pytest.raises(PermissionDeniedError):
        referrals.issue_archive_token(custodian("Third"), session, asked.pk, now=now)
    issued = referrals.issue_archive_token(first, session, asked.pk, now=now)
    with pytest.raises(DownloadUsedError):
        referrals.collect_archive(first, session, asked.pk, issued.token, bytes_of, now=now + timedelta(seconds=61))
    with pytest.raises(DownloadUsedError):
        referrals.collect_archive(first, "t" * 64, asked.pk, issued.token, bytes_of, now=now)

    def out_of_reach(_: SafeguardingReferralExport) -> bytes:
        raise FileStoreUnavailableError

    with pytest.raises(FileStoreUnavailableError):
        referrals.collect_archive(first, session, asked.pk, issued.token, out_of_reach, now=now)
    assert referrals.collect_archive(first, session, asked.pk, issued.token, bytes_of, now=now) == data
    with pytest.raises(ArchiveDeliveredError):
        referrals.collect_archive(first, session, asked.pk, issued.token, bytes_of, now=now)
    with pytest.raises(ArchiveDeliveredError):
        referrals.issue_archive_token(second, session, asked.pk, now=now)


def test_a_conversation_can_be_held_and_erased_people_are_found_by_it() -> None:
    one, two = colleagues()
    room = talk(one, two)
    with rls_transaction(SYSTEM_CONTEXT):
        assert lock_person("chat_room", room.room_id).subject_id == room.room_id

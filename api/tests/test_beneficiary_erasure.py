"""Erasing a beneficiary: what goes, what stays, and how it meets merges, legal holds and restores."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from django.core.management import call_command
from django.test import Client
from django.utils import timezone

from apps.beneficiaries.domain.values import BeneficiaryStatus
from apps.beneficiaries.models import (
    Beneficiary,
    BeneficiaryMergeRequest,
    BeneficiaryObservation,
    FamilyMember,
    FamilyNote,
    MergeRequestStatus,
)
from apps.beneficiaries.services import household, merges, records
from apps.documents.domain.purposes import Purpose
from apps.documents.models import Document
from apps.documents.services.access import Place
from apps.documents.services.subjects import SubjectScope, hold_own_scope
from apps.documents.services.uploads import register_document
from apps.education.models import (
    AcademicRecord,
    GraduateProfile,
    SurveyStaffNote,
    SurveySubmission,
    TranscriptStaffNote,
    TranscriptSubmission,
)
from apps.education.services import academic
from apps.filestore.worker import sweep_discarded
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser
from apps.messaging.services import threads
from apps.platform.domain.errors import ConflictError, PermissionDeniedError
from apps.platform.models import OutboxMessage, RestoreTombstone
from apps.platform.records import ExpectedVersion
from apps.platform.services.audit import verify_audit_chain
from apps.platform.services.durable_store import FileStore
from apps.platform.services.paging import Page
from apps.platform.services.personal_data import ERASED_TEXT
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.models import ErasureRequest, LegalHold, SubjectKey
from apps.retention.services.erasure import decide_erasure, replay_erasure, request_erasure, run_erasure
from apps.retention.services.legal_holds import list_holds, place_hold, release_hold
from tests import file_world
from tests.concurrency import blocked
from tests.conftest import under
from tests.file_samples import plain_pdf
from tests.people import (
    give,
    graduate_scope,
    new_beneficiary,
    new_graduate,
    new_school,
    on_server_database,
    send,
    signed_in,
    staff,
)

pytestmark = pytest.mark.django_db
WORD = "Zawadi"
OURS = ("schools", "beneficiaries", "education", "messaging")


@pytest.fixture
def store(tmp_path: Path, settings: Any) -> FileStore:
    settings.RESTORE_CONTROL_DIRECTORY = str(tmp_path / "controls")
    return FileStore(tmp_path / "controls")


def current(row: Beneficiary) -> Beneficiary:
    with rls_transaction(SYSTEM_CONTEXT):
        return Beneficiary.objects.get(pk=row.pk)


def merge(source: Beneficiary, target: Beneficiary) -> None:
    source, target = current(source), current(target)
    asked = merges.request_merge(
        staff(Role.RECORDS_STEWARD),
        source.pk,
        target.pk,
        source_version=source.version,
        target_version=target.version,
        reason="Same person",
    )
    merges.approve_merge(staff(Role.SYSTEM_ADMIN), asked.pk)


def approved(row: Beneficiary) -> ErasureRequest:
    steward, admin = staff(Role.RECORDS_STEWARD), staff(Role.SYSTEM_ADMIN)
    asked = request_erasure(steward, "beneficiary", row.pk, "They asked in writing", now=timezone.now())
    return decide_erasure(admin, asked.pk, approve=True, now=timezone.now())


def erase(row: Beneficiary, store: FileStore) -> None:
    assert run_erasure(approved(row).pk, store, now=timezone.now()).status == "completed"


def write_everywhere(actor: AppUser, row: Beneficiary, word: str, year: str) -> uuid.UUID:
    """Put ``word`` in every field that takes text, and return the conversation."""
    now, today = timezone.now(), timezone.localdate()
    records.change_status(actor, row.pk, ExpectedVersion(row.version), BeneficiaryStatus.ON_HOLD, note=word)
    term = academic.add_academic_record(actor, row.pk, year, "Term 1", academic.TermResults("Form 2", notes=word))
    academic.withdraw_academic_record(actor, row.pk, term.pk, ExpectedVersion(1), word)
    thread = threads.open_thread(actor, row.pk, word, word)
    with rls_transaction(SYSTEM_CONTEXT):
        archived = {"archived_at": now, "archived_by": actor, "archive_reason": word}
        Beneficiary.objects.filter(pk=row.pk).update(level=word, county=word, case_owner=word, last_contact_on=today)
        texts = ("phone", "email", "occupation", "gender", "marital_status", "employment_status", "education_level")
        member = FamilyMember.objects.create(
            beneficiary=row,
            created_by=actor,
            date_of_birth=today,
            **dict.fromkeys((*texts, "monthly_income", "id_number", "notes", "full_name", "relationship"), word),
            **archived,
        )
        FamilyNote.objects.create(
            beneficiary=row, member=member, author=actor, category=word, body=word, noted_on=today, **archived
        )
        BeneficiaryObservation.objects.create(
            beneficiary=row,
            author=actor,
            tone="positive",
            observed_on=today,
            **dict.fromkeys(("title", "description", "category", "subject"), word),
            **archived,
        )
        survey = SurveySubmission.objects.create(
            beneficiary=row,
            instrument_id="INS-CHECKIN",
            instrument_version=1,
            status="submitted",
            submitted_at=now,
            assigned_on=today,
            assigned_by=actor,
            answers={"q1": word},
        )
        SurveyStaffNote.objects.create(survey=survey, author=actor, body=word)
        transcript = TranscriptSubmission.objects.create(
            beneficiary=row,
            institution=word,
            year=int(year),
            period="Full year",
            file_name=f"{word}.pdf",
            file_size=1,
            file_type="application/pdf",
            uploaded_on=today,
            status="returned",
            return_reason=word,
            reviewed_by=actor,
        )
        TranscriptStaffNote.objects.create(transcript=transcript, author=actor, body=word)
    return thread.pk


def our_rows() -> dict[str, list[dict[str, Any]]]:
    from django.apps import apps

    with rls_transaction(SYSTEM_CONTEXT):
        return {
            model._meta.label: list(model._default_manager.values())
            for label in OURS
            for model in apps.get_app_config(label).get_models()
        }


def test_nothing_written_about_the_person_is_left(store: FileStore) -> None:
    school, admin = new_school(), staff(Role.SYSTEM_ADMIN)
    account, row = new_graduate(school, WORD)
    duplicate, other = new_beneficiary(school, WORD), new_beneficiary(school, "Baraka Example")
    kept_thread = write_everywhere(admin, other, "Baraka", "2024")
    thread = write_everywhere(admin, row, WORD, "2025")
    write_everywhere(admin, duplicate, WORD, "2024")
    with rls_transaction(SYSTEM_CONTEXT):
        GraduateProfile.objects.create(
            beneficiary=row, updated_by=admin, kcse_year=2020, enrolments=[{"course": WORD}], follow_up_reason=WORD
        )
    merge(duplicate, row)
    waiting = merges.request_merge(
        staff(Role.RECORDS_STEWARD),
        other.pk,
        row.pk,
        source_version=current(other).version,
        target_version=current(row).version,
        reason=f"Also {WORD}",
    )
    version = current(row).version
    assert str(our_rows()).count(WORD) > 40

    # Asking under the duplicate covers the record that was kept.
    erase(duplicate, store)

    assert WORD not in str(our_rows())
    for erased in (current(row), current(duplicate)):
        assert (erased.full_name, erased.user_id, erased.archive_reason) == (ERASED_TEXT, None, ERASED_TEXT)
        assert erased.archived_at is not None
    assert current(row).version > version
    assert [item.note for item in records.list_status_history(admin, row.pk).items] == [ERASED_TEXT] * 2
    assert {item.body for item in threads.read_thread(admin, thread)[1].items} == {ERASED_TEXT}
    with rls_transaction(SYSTEM_CONTEXT):
        assert AppUser.objects.filter(pk=account.pk).exists()
        assert BeneficiaryMergeRequest.objects.get(pk=waiting.pk).status == MergeRequestStatus.LAPSED
        assert AcademicRecord.objects.filter(beneficiary__in=[row, duplicate]).count() == 4
        named = OutboxMessage.objects.filter(event_type="thread.message_posted")
        assert [message.payload.get("thread_id") for message in named if "erased" not in message.payload] == [
            str(kept_thread)
        ]
        assert verify_audit_chain()[1] is None
    assert current(other).county == "Baraka"
    assert [item.body for item in threads.read_thread(admin, kept_thread)[1].items] == ["Baraka"]


def test_the_stored_files_of_every_record_of_the_person_are_deleted(store: FileStore, private_files: Path) -> None:
    school, steward = new_school(), staff(Role.RECORDS_STEWARD)
    kept, duplicate, other = (new_beneficiary(school) for _ in range(3))
    with rls_transaction(SYSTEM_CONTEXT):
        transcript = TranscriptSubmission.objects.create(
            beneficiary=kept,
            institution="Hillside College",
            year=2024,
            period="Full year",
            file_name="Marks.pdf",
            file_size=1,
            file_type="application/pdf",
            uploaded_on=timezone.localdate(),
        )
    client = signed_in(steward)
    documents = {}
    with file_world.records() as known:
        for owner in (kept, duplicate, transcript, other):
            known.scopes[owner.pk] = SubjectScope(ScopeType.ORGANIZATION, None)
            added = file_world.register(
                client, subject_type="test_record", subject_id=str(owner.pk), scope_type=None, file_name="Marks.pdf"
            )
            documents[owner.pk] = added.json()["id"]
            assert file_world.send(client, documents[owner.pk], plain_pdf()).status_code == 202
        call_command("process_files", "--once")
        with rls_transaction(SYSTEM_CONTEXT):
            TranscriptSubmission.objects.filter(pk=transcript.pk).update(document_id=documents[kept.pk])
        merge(duplicate, kept)
        erase(duplicate, store)
    sweep_discarded(timezone.now())

    with rls_transaction(SYSTEM_CONTEXT):
        assert [str(pk) for pk in Document.objects.values_list("pk", flat=True)] == [documents[other.pk]]
        assert TranscriptSubmission.objects.get(pk=transcript.pk).file_name == ERASED_TEXT
    assert len([path for path in private_files.rglob("*") if path.is_file()]) == 1


def test_a_request_about_someone_erased_never_runs_again(store: FileStore) -> None:
    school, client = new_school(), signed_in(staff(Role.RECORDS_STEWARD))
    creating, body = "/api/v1/beneficiaries", {"school_id": str(school.pk), "full_name": WORD, "stage": "Graduate"}
    made = send(client, creating, body, key="made")
    assert made.status_code == 201, made.content
    row = Beneficiary(pk=made.json()["id"])
    path = f"{creating}/{row.pk}"
    assert send(client, path, {"county": "Kisumu"}, version=1, method="patch", key="moved").status_code == 200

    erase(row, store)

    before = current(row).version
    for again in (
        send(client, creating, body, key="made"),
        send(client, creating, {**body, "full_name": "Neema"}, key="made"),
        send(client, path, {"county": "Kisumu"}, version=1, method="patch", key="moved"),
        send(client, path, {"county": "Nakuru"}, version=before, method="patch", key="moved"),
    ):
        assert (again.status_code, again.json()["error"]["code"]) == (409, "idempotency_conflict")
    with rls_transaction(SYSTEM_CONTEXT):
        assert Beneficiary.objects.count() == 1
    assert current(row).version == before


@pytest.mark.parametrize("decision", ["reject", "approve"])
@pytest.mark.parametrize("erased", ["source", "target"])
def test_a_request_about_a_merge_is_a_conflict_once_either_person_is_erased(
    store: FileStore, decision: str, erased: str
) -> None:
    school = new_school()
    steward, admin = signed_in(staff(Role.RECORDS_STEWARD)), signed_in(staff(Role.SYSTEM_ADMIN))

    def ask() -> tuple[dict[str, Beneficiary], list[Callable[[], Any]]]:
        pair = {side: new_beneficiary(school) for side in ("source", "target")}
        body = {
            "target_id": str(pair["target"].pk),
            "source_version": 1,
            "target_version": 1,
            "reason": "Same person",
        }
        path = f"/api/v1/beneficiaries/{pair['source'].pk}/merge-requests"
        asking = partial(send, steward, path, body, key=str(uuid.uuid4()))
        asked = asking()
        assert asked.status_code == 201, asked.content
        path = f"/api/v1/beneficiary-merge-requests/{asked.json()['id']}/{decision}"
        deciding = partial(send, admin, path, {"note": "We compared both records"}, key=str(uuid.uuid4()))
        decided = deciding()
        assert decided.status_code == 200, decided.content
        return pair, [asking, deciding]

    (pair, about_erased), (_, about_others) = ask(), ask()
    erase(pair[erased], store)
    for again in about_erased:
        answer = again()
        assert (answer.status_code, answer.json().get("error", {}).get("code")) == (409, "idempotency_conflict")
    assert [again().headers.get("Idempotent-Replayed") for again in about_others] == ["true", "true"]


def _files_on_scopes(client: Client, *rows: Beneficiary) -> list[str]:
    """One stored file on each graduate's scope, named after them."""
    for row in rows:
        graduate_scope(row)
        added = file_world.register(client, scope_type="GRADUATE", scope_id=str(row.pk), file_name=f"{WORD}.pdf")
        assert added.status_code == 201
        assert file_world.send(client, added.json()["id"], plain_pdf()).status_code == 202
    call_command("process_files", "--once")
    with rls_transaction(SYSTEM_CONTEXT):
        return [str(Document.objects.get(scope_id=row.pk).pk) for row in rows]


def _stored(folder: Path) -> int:
    sweep_discarded(timezone.now())
    return len([path for path in folder.rglob("*") if path.is_file()])


@pytest.mark.parametrize("asked_about_duplicate", [False, True], ids=["kept record", "merged record"])
def test_files_on_the_scope_of_a_graduate_go_with_them(
    store: FileStore, private_files: Path, asked_about_duplicate: bool
) -> None:
    school = new_school()
    kept, duplicate, other = (new_beneficiary(school, WORD) for _ in range(3))
    client = signed_in(staff(Role.RECORDS_STEWARD))
    documents = _files_on_scopes(client, kept, duplicate, other)
    merge(duplicate, kept)
    assert _stored(private_files) == 3

    erase(duplicate if asked_about_duplicate else kept, store)

    assert [client.get(f"/api/v1/documents/{pk}").status_code for pk in documents] == [404, 404, 200]
    assert _stored(private_files) == 1
    again = file_world.register(client, scope_type="GRADUATE", scope_id=str(duplicate.pk), file_name=f"{WORD}.pdf")
    assert (again.status_code, "erased" in again.json()["error"]["message"]) == (409, True)
    assert file_world.register(client, scope_type="GRADUATE", scope_id=str(other.pk)).status_code == 201


def test_a_legal_hold_keeps_the_files_on_the_scope_of_a_graduate(store: FileStore, private_files: Path) -> None:
    school = new_school()
    kept, duplicate = new_beneficiary(school, WORD), new_beneficiary(school, WORD)
    client, steward = signed_in(staff(Role.RECORDS_STEWARD)), staff(Role.RECORDS_STEWARD)
    documents = _files_on_scopes(client, kept, duplicate)
    merge(duplicate, kept)
    place_hold(steward, "beneficiary", duplicate.pk, "Court order", now=timezone.now())
    with pytest.raises(ConflictError, match="legal retention hold"):
        erase(kept, store)
    assert [client.get(f"/api/v1/documents/{pk}").status_code for pk in documents] == [200, 200]
    assert _stored(private_files) == 2


@pytest.mark.django_db(transaction=True)
def test_a_file_added_to_a_graduates_scope_while_they_are_erased_is_refused(store: FileStore) -> None:
    if not on_server_database():
        pytest.skip("Needs the production database engine")
    row, steward = new_beneficiary(new_school(), WORD), staff(Role.RECORDS_STEWARD)
    graduate_scope(row)
    place = Place(Purpose.REPORT_CARD, ScopeType.GRADUATE, row.pk)
    waiting = approved(row)
    with rls_transaction(SYSTEM_CONTEXT):
        hold_own_scope(row.pk)
        added = blocked(lambda: register_document(steward, place, f"{WORD}.pdf"))
        run_erasure(waiting.pk, store, now=timezone.now())
    refused = added()
    assert isinstance(refused, ConflictError)
    assert "erased" in refused.message
    with rls_transaction(SYSTEM_CONTEXT):
        assert not Document.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_an_erasure_waits_for_a_file_being_added_to_the_scope_and_deletes_it(store: FileStore) -> None:
    if not on_server_database():
        pytest.skip("Needs the production database engine")
    row, steward = new_beneficiary(new_school(), WORD), staff(Role.RECORDS_STEWARD)
    graduate_scope(row)
    waiting = approved(row)
    with rls_transaction(SYSTEM_CONTEXT):
        register_document(steward, Place(Purpose.REPORT_CARD, ScopeType.GRADUATE, row.pk), f"{WORD}.pdf")
        erased = blocked(lambda: run_erasure(waiting.pk, store, now=timezone.now()).status)
    assert erased() == "completed"
    with rls_transaction(SYSTEM_CONTEXT):
        assert not Document.objects.exists()


def test_an_empty_reason_stays_empty(store: FileStore) -> None:
    row, admin = new_beneficiary(new_school()), staff(Role.SYSTEM_ADMIN)
    member = household.add_family_member(admin, row.pk, {"full_name": WORD, "relationship": "Aunt"})
    erase(row, store)
    with rls_transaction(SYSTEM_CONTEXT):
        member.refresh_from_db()
    assert (member.archive_reason, member.archived_at) == ("", None)


def test_nobody_writes_about_an_erased_person_again(store: FileStore) -> None:
    row, admin = new_beneficiary(new_school()), staff(Role.SYSTEM_ADMIN)
    erase(row, store)
    with pytest.raises(ConflictError, match="archived"):
        household.add_family_member(admin, row.pk, {"full_name": WORD, "relationship": "Aunt"})
    with pytest.raises(ConflictError, match="has been erased"):
        records.restore_beneficiary(admin, row.pk, ExpectedVersion(current(row).version))


@pytest.mark.security_authz
def test_a_hold_on_any_record_of_the_person_protects_all_of_them(store: FileStore) -> None:
    school, steward = new_school(), staff(Role.RECORDS_STEWARD)
    kept, first, second = (new_beneficiary(school) for _ in range(3))
    merge(first, kept)
    merge(second, kept)
    asked = approved(first)
    hold = place_hold(steward, "beneficiary", second.pk, "Court order", now=timezone.now())
    with pytest.raises(ConflictError, match="legal retention hold"):
        run_erasure(asked.pk, store, now=timezone.now())
    release_hold(steward, hold.pk, now=timezone.now())
    # Recorded under one duplicate, the erasure has begun for the kept record and the other one too.
    with rls_transaction(SYSTEM_CONTEXT):
        ErasureRequest.objects.filter(pk=asked.pk).update(status="recorded", control_id=uuid.uuid4())
    for row in (kept, second):
        with pytest.raises(ConflictError, match="already begun"):
            place_hold(steward, "beneficiary", row.pk, "Court order", now=timezone.now())


@pytest.mark.security_authz
def test_records_are_not_merged_once_an_erasure_has_begun() -> None:
    school, steward, admin = new_school(), staff(Role.RECORDS_STEWARD), staff(Role.SYSTEM_ADMIN)
    kept, merged, joining = (new_beneficiary(school) for _ in range(3))
    merge(merged, kept)
    kept = current(kept)

    def ask() -> BeneficiaryMergeRequest:
        return merges.request_merge(
            steward, joining.pk, kept.pk, source_version=1, target_version=kept.version, reason="Same person"
        )

    waiting = ask()
    asked = approved(merged)
    with rls_transaction(SYSTEM_CONTEXT):
        ErasureRequest.objects.filter(pk=asked.pk).update(status="recorded", control_id=uuid.uuid4())
    with pytest.raises(ConflictError, match="has begun"):
        merges.approve_merge(admin, waiting.pk)
    with pytest.raises(ConflictError, match="has begun"):
        ask()
    assert merges.reject_merge(admin, waiting.pk, "Two people").status == MergeRequestStatus.REJECTED


@pytest.mark.security_authz
def test_staff_decide_nothing_about_their_own_beneficiary_record() -> None:
    school, page, steward = new_school(), Page(offset=0, limit=10), staff(Role.RECORDS_STEWARD)
    person, row = new_graduate(school)
    admin = give(person, Role.SYSTEM_ADMIN)
    duplicate = new_beneficiary(school)
    merge(duplicate, row)
    now = timezone.now()
    hold = place_hold(steward, "beneficiary", duplicate.pk, "Under inquiry", now=now)
    with under(admin):
        assert list_holds(person, page, now=now).items == []
    with under(admin), pytest.raises(PermissionDeniedError):
        release_hold(person, hold.pk, now=now)
    release_hold(steward, hold.pk, now=now)
    for own in (row, duplicate):
        with under(admin), pytest.raises(PermissionDeniedError):
            place_hold(person, "beneficiary", own.pk, "Mine", now=now)
        with under(admin), pytest.raises(PermissionDeniedError):
            request_erasure(person, "beneficiary", own.pk, "Mine", now=now)
    asked = request_erasure(steward, "beneficiary", duplicate.pk, "Asked", now=now)
    with under(admin), pytest.raises(PermissionDeniedError):
        decide_erasure(person, asked.pk, approve=True, now=now)


def test_a_backup_from_before_the_merge_gives_up_both_records(store: FileStore) -> None:
    school = new_school()
    kept, duplicate = new_beneficiary(school, WORD), new_beneficiary(school, WORD)
    merge(duplicate, kept)
    erase(duplicate, store)
    # As the backup has them: two records that nothing connects, and no trace of the erasure.
    with rls_transaction(SYSTEM_CONTEXT):
        SubjectKey.objects.all().delete()
        for pk in (kept.pk, duplicate.pk):
            Beneficiary.objects.filter(pk=pk).update(
                full_name=WORD, merged_into=None, archived_at=None, archived_by=None, archive_reason=""
            )
        control = RestoreTombstone.objects.get(control_type="subject_erased")
        assert replay_erasure(control, timezone.now())
    assert [current(row).full_name for row in (kept, duplicate)] == [ERASED_TEXT] * 2


@pytest.mark.production_database
@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_an_erasure_that_waited_for_a_merge_sees_the_hold_on_what_joined() -> None:
    if not on_server_database():
        pytest.skip("Needs the production database engine")
    school, steward, now = new_school(), staff(Role.RECORDS_STEWARD), timezone.now()
    kept, joining = new_beneficiary(school), new_beneficiary(school)
    asked = merges.request_merge(steward, joining.pk, kept.pk, source_version=1, target_version=1, reason="Same person")
    place_hold(steward, "beneficiary", joining.pk, "Court order", now=now)
    admin = staff(Role.SYSTEM_ADMIN)
    with rls_transaction(SYSTEM_CONTEXT):
        merges.approve_merge(admin, asked.pk)
        waiting = blocked(lambda: request_erasure(steward, "beneficiary", kept.pk, "They asked", now=now))
    refused = waiting()
    assert isinstance(refused, ConflictError), refused
    assert "legal retention hold" in refused.message
    with rls_transaction(SYSTEM_CONTEXT):
        assert LegalHold.objects.filter(released_at__isnull=True).count() == 1
        assert not ErasureRequest.objects.exists()

"""Staged imports: cleaning, preview, applying once, and applying again."""

from __future__ import annotations

import hashlib
import threading
import time
import unicodedata
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from cryptography.fernet import Fernet
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.identity.services.grants import disable_user
from apps.imports.domain import targets
from apps.imports.domain.cleaning import clean_text
from apps.imports.domain.rows import BeneficiaryRow, SchoolRow
from apps.imports.domain.targets import register_import_target
from apps.imports.models import ImportBatch, ImportRow, SourceIdentity
from apps.imports.services import batches
from apps.imports.services.people import rows_about
from apps.platform.domain.errors import ConflictError, DomainError, PermissionDeniedError, ValidationError
from apps.platform.models import AuditEvent
from apps.platform.services.audit import verify_audit_chain
from apps.platform.services.personal_data import Subject, registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import grant
from tests.import_targets import MemoryTarget
from tests.test_database_security import _run_together

pytestmark = [pytest.mark.django_db]
MakeUser = Callable[..., AppUser]
SOURCE = "register"


@pytest.fixture(autouse=True)
def _sources(settings: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    settings.IMPORT_SOURCES = [SOURCE, "schools-office"]
    monkeypatch.setattr(targets, "_TARGETS", {})


@pytest.fixture
def people() -> MemoryTarget:
    target = MemoryTarget("beneficiary", BeneficiaryRow, {"school_key": "school"}, "full_name")
    register_import_target(target)
    return target


@pytest.fixture
def schools() -> MemoryTarget:
    target = MemoryTarget("school", SchoolRow, {}, "name")
    register_import_target(target)
    return target


@pytest.fixture
def staff(make_user: MakeUser) -> tuple[AppUser, AppUser]:
    return make_user(Role.RECORDS_STEWARD), make_user(Role.SYSTEM_ADMIN)


def _person(key: str = "B-1", name: str = "Asha Example", **extra: Any) -> dict[str, Any]:
    return {"source_key": key, "full_name": name, "stage": "Graduate", **extra}


def _staged(uploader: AppUser, *rows: dict[str, Any], kind: str = "beneficiary") -> ImportBatch:
    now = timezone.now()
    batch = batches.create_batch(uploader, kind, SOURCE, now=now)
    batches.add_rows(uploader, batch.pk, rows, now=now)
    return batches.preview_batch(uploader, batch.pk, now=now)


def _apply(committer: AppUser, batch: ImportBatch) -> ImportBatch:
    return batches.commit_batch(committer, batch.pk, batch.preview_digest, now=timezone.now())


def _actions(batch: ImportBatch) -> list[str]:
    return list(ImportRow.objects.filter(batch=batch).order_by("row_number").values_list("action", flat=True))


@pytest.mark.parametrize(
    ("raw", "cleaned"),
    [
        ("=SUM(A1:A9)", "SUM(A1:A9)"),
        (" \t@cmd", "cmd"),
        ("\u200b=1+1", "1+1"),
        ("\uff1dHYPERLINK", "HYPERLINK"),
        ("=-+@x", "x"),
        ("\u200d=1+1", "1+1"),
        ("=\u200d-1", "1"),
        ("Line\r\ntwo\x07", "Line two"),
        ("Otieno\u202eevil", "Otienoevil"),
        ("Jean-Pierre O'Neil", "Jean-Pierre O'Neil"),
        ("Nyawi\u0303ra", "Nyawi\u0303ra"),
    ],
)
def test_text_is_cleaned(raw: str, cleaned: str) -> None:
    assert clean_text(raw) == unicodedata.normalize("NFC", cleaned)


def test_only_text_is_cleaned_and_the_preview_says_so(people: MemoryTarget, staff: tuple[AppUser, AppUser]) -> None:
    batch = _staged(staff[0], _person(name="=Asha\x01", guardian_phone="+254700000000"))
    row = ImportRow.objects.get(batch=batch)
    assert row.values["full_name"] == "Asha"
    assert row.values["guardian_phone"] == "+254700000000"
    assert row.cleaned_fields == ["full_name"]
    assert row.action == "create"


@pytest.mark.parametrize(
    "extra",
    [
        {"stage": "Unknown"},
        {"date_of_birth": "31/12/2001"},
        {"guardian_phone": "=254700000000"},
        {"surprise": "x"},
        {"full_name": 7},
        {"full_name": "==="},
        {"source_key": ""},
    ],
)
def test_a_row_outside_the_schema_blocks_the_whole_import(
    people: MemoryTarget, staff: tuple[AppUser, AppUser], extra: dict[str, Any]
) -> None:
    batch = _staged(staff[0], _person("B-1"), {**_person("B-2", "Other"), **extra})
    assert _actions(batch) == ["create", "invalid"]
    with pytest.raises(ConflictError, match="not valid"):
        _apply(staff[1], batch)
    assert not people.records


def test_a_preview_changes_nothing(people: MemoryTarget, staff: tuple[AppUser, AppUser]) -> None:
    _staged(staff[0], _person())
    assert not people.records
    assert not SourceIdentity.objects.exists()


def test_running_the_same_import_again_creates_nobody(people: MemoryTarget, staff: tuple[AppUser, AppUser]) -> None:
    rows = [_person("B-1"), _person("B-2", "Baraka Example")]
    _apply(staff[1], _staged(staff[0], *rows))
    again = _staged(staff[0], *rows)
    assert _actions(again) == ["unchanged", "unchanged"]
    _apply(staff[1], again)
    assert len(people.records) == 2
    changed = _staged(staff[0], _person("B-1", "Asha Renamed"), rows[1])
    assert _actions(changed) == ["update", "unchanged"]
    _apply(staff[1], changed)
    assert sorted(record["full_name"] for record in people.records.values()) == ["Asha Renamed", "Baraka Example"]


def test_a_record_that_already_exists_is_linked_not_copied(
    people: MemoryTarget, staff: tuple[AppUser, AppUser]
) -> None:
    existing = uuid.uuid4()
    people.records[existing] = {"full_name": "Asha Example"}
    batch = _staged(staff[0], _person())
    assert _actions(batch) == ["link"]
    _apply(staff[1], batch)
    assert list(people.records) == [existing]
    assert SourceIdentity.objects.get().target_id == existing


def test_one_key_twice_in_a_file_is_refused(people: MemoryTarget, staff: tuple[AppUser, AppUser]) -> None:
    assert _actions(_staged(staff[0], _person("B-1"), _person("B-1", "Other"))) == ["invalid", "invalid"]


def test_a_known_person_and_a_new_row_for_the_same_record_are_refused(
    people: MemoryTarget, staff: tuple[AppUser, AppUser]
) -> None:
    _apply(staff[1], _staged(staff[0], _person("B-1")))
    batch = _staged(staff[0], _person("B-1"), _person("B-2"))
    assert _actions(batch) == ["unchanged", "invalid"]


def test_a_school_is_found_by_its_key_in_the_same_source(
    people: MemoryTarget, schools: MemoryTarget, staff: tuple[AppUser, AppUser]
) -> None:
    row = _person(school_key="S-1")
    assert _actions(_staged(staff[0], row)) == ["invalid"]
    school = {"source_key": "S-1", "name": "Example School", "county": "Nairobi", "category": "National"}
    _apply(staff[1], _staged(staff[0], school, kind="school"))
    _apply(staff[1], _staged(staff[0], row))
    assert [record["school_key"] for record in people.records.values()] == [str(next(iter(schools.records)))]


def test_repeating_a_commit_changes_nothing_and_a_failed_one_leaves_nothing(
    people: MemoryTarget, staff: tuple[AppUser, AppUser]
) -> None:
    batch = _staged(staff[0], _person("B-1"), _person("B-2", "Other"))
    people.fail_on = "B-2"
    with pytest.raises(RuntimeError):
        _apply(staff[1], batch)
    assert not SourceIdentity.objects.exists()
    batch.refresh_from_db()
    assert batch.status == "previewed"
    people.fail_on = ""
    people.records.clear()
    _apply(staff[1], batch)
    events = AuditEvent.objects.count()
    assert _apply(staff[1], batch).status == "committed"
    assert (len(people.records), AuditEvent.objects.count()) == (2, events)


@pytest.mark.parametrize("change", ["rows", "target", "stored row", "digest"])
def test_a_change_after_the_preview_stops_the_commit(
    people: MemoryTarget, staff: tuple[AppUser, AppUser], change: str
) -> None:
    _apply(staff[1], _staged(staff[0], _person("B-1")))
    batch = _staged(staff[0], _person("B-1", "Asha Renamed"))
    digest = batch.preview_digest
    if change == "rows":
        batches.add_rows(staff[0], batch.pk, [_person("B-3", "Late")], now=timezone.now())
    elif change == "target":
        next(iter(people.records.values()))["county"] = "Kisumu"
    elif change == "stored row":
        row = ImportRow.objects.get(batch=batch)
        row.values["full_name"] = "Someone else"
        row.save()
    else:
        digest = "0" * 64
    with pytest.raises(ConflictError):
        batches.commit_batch(staff[1], batch.pk, digest, now=timezone.now())
    assert [record["full_name"] for record in people.records.values()] == ["Asha Example"]


def test_the_uploader_cannot_apply_their_own_import(people: MemoryTarget, staff: tuple[AppUser, AppUser]) -> None:
    batch = _staged(staff[1], _person())
    with pytest.raises(PermissionDeniedError, match="other than the uploader"):
        _apply(staff[1], batch)
    with pytest.raises(IntegrityError), transaction.atomic():
        ImportBatch.objects.filter(pk=batch.pk).update(committed_by=staff[1])


def test_someone_the_uploader_just_appointed_cannot_apply_it(
    people: MemoryTarget, staff: tuple[AppUser, AppUser], make_user: MakeUser
) -> None:
    now, helper = timezone.now(), make_user()
    grant(helper, Role.RECORDS_STEWARD, approved_by=staff[1], created_at=now, valid_from=now)
    with pytest.raises(PermissionDeniedError, match="seven days"):
        _apply(helper, _staged(staff[1], _person()))
    assert _apply(helper, _staged(staff[0], _person("B-2", "Other"))).status == "committed"


def test_a_file_from_someone_since_disabled_is_not_applied(
    people: MemoryTarget, staff: tuple[AppUser, AppUser]
) -> None:
    batch = _staged(staff[0], _person())
    disable_user(staff[1], staff[0].pk, "Left")
    with pytest.raises(ConflictError, match="can no longer sign in"):
        _apply(staff[1], batch)


def test_only_records_staff_can_import(people: MemoryTarget, make_user: MakeUser) -> None:
    with pytest.raises(PermissionDeniedError):
        batches.create_batch(make_user(Role.SCHOOL_LIAISON), "beneficiary", SOURCE, now=timezone.now())


def test_unknown_kinds_and_sources_are_refused(people: MemoryTarget, staff: tuple[AppUser, AppUser]) -> None:
    for kind, source in (("payroll", SOURCE), ("beneficiary", "Register")):
        with pytest.raises(ValidationError):
            batches.create_batch(staff[0], kind, source, now=timezone.now())


def test_the_audit_trail_names_counts_but_no_values(people: MemoryTarget, staff: tuple[AppUser, AppUser]) -> None:
    _apply(staff[1], _staged(staff[0], _person()))
    committed = AuditEvent.objects.get(action="import.commit")
    assert (committed.metadata["create"], committed.metadata["rows"]) == (1, 1)
    assert not any("Asha" in str(event.metadata) for event in AuditEvent.objects.all())
    assert verify_audit_chain()[1] is None


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("source_key", "B-1\u202e"),
        ("source_key", "B\u200b-1"),
        ("source_key", "B-1\n"),
        ("school_key", "S-1\u200d"),
        ("no\u202ete", "x"),
    ],
)
def test_hidden_characters_outside_free_text_are_refused_and_never_stored(
    people: MemoryTarget, staff: tuple[AppUser, AppUser], column: str, value: str
) -> None:
    now = timezone.now()
    batch = batches.create_batch(staff[0], "beneficiary", SOURCE, now=now)
    with pytest.raises(ValidationError, match="Row 2 has hidden characters"):
        batches.add_rows(staff[0], batch.pk, [_person(), _person("B-2") | {column: value}], now=now)
    assert not ImportRow.objects.exists()


def test_a_key_that_is_not_valid_is_shown_without_its_formula_start(
    people: MemoryTarget, staff: tuple[AppUser, AppUser]
) -> None:
    row = ImportRow.objects.get(batch=_staged(staff[0], _person("=1+1"), _person("B-1")), row_number=1)
    assert (row.source_key, row.action) == ("1+1", "invalid")


def test_a_key_cannot_be_guessed_from_its_digest(settings: Any) -> None:
    digest = batches.key_digest("beneficiary", SOURCE, "B-1")
    assert digest != hashlib.sha256(f"beneficiary\x1f{SOURCE}\x1fB-1".encode()).hexdigest()
    settings.SOURCE_KEY_DIGEST_KEYS = [Fernet.generate_key().decode("ascii")]
    assert batches.key_digest("beneficiary", SOURCE, "B-1") != digest


def test_a_new_digest_key_still_recognises_everyone_imported_before(
    people: MemoryTarget, staff: tuple[AppUser, AppUser], settings: Any
) -> None:
    _apply(staff[1], _staged(staff[0], _person()))
    known = SourceIdentity.objects.get()
    settings.SOURCE_KEY_DIGEST_KEYS = [Fernet.generate_key().decode("ascii"), *settings.SOURCE_KEY_DIGEST_KEYS]
    again = _staged(staff[0], _person(name="Asha Renamed"), _person("B-2", "Other Example"))
    assert _actions(again) == ["update", "create"]
    # Rows of a known person share the stored digest, which is how an erasure or a hold finds them.
    assert ImportRow.objects.get(batch=again, row_number=1).key_digest == known.key_digest
    _apply(staff[1], again)
    assert SourceIdentity.objects.count() == len(people.records) == 2
    SourceIdentity.objects.filter(pk=known.pk).update(erased=True)
    with pytest.raises(ValidationError, match="Row 2 is about someone whose data was erased"):
        _staged(staff[0], _person("B-3", "New Example"), _person())


def test_nothing_about_an_erased_person_is_stored_again(people: MemoryTarget, staff: tuple[AppUser, AppUser]) -> None:
    _apply(staff[1], _staged(staff[0], _person()))
    waiting = _staged(staff[0], _person(name="Asha Renamed"))
    SourceIdentity.objects.update(erased=True)
    stored = ImportRow.objects.count()
    with pytest.raises(ValidationError, match="erased"):
        _staged(staff[0], _person())
    assert ImportRow.objects.count() == stored
    # Uploaded before the erasure, so it is caught when it is worked out again.
    assert _actions(batches.preview_batch(staff[0], waiting.pk, now=timezone.now())) == ["invalid"]


def test_rows_staged_before_a_key_change_are_still_found_afterwards(
    people: MemoryTarget, staff: tuple[AppUser, AppUser], settings: Any
) -> None:
    waiting = _staged(staff[0], _person(name="Asha Before"))
    settings.SOURCE_KEY_DIGEST_KEYS = [Fernet.generate_key().decode("ascii"), *settings.SOURCE_KEY_DIGEST_KEYS]
    _apply(staff[1], _staged(staff[0], _person(), _person("B-2", "Other Example")))
    known = SourceIdentity.objects.get(key_digest=batches.key_digest("beneficiary", SOURCE, "B-1"))
    found = rows_about(Subject("beneficiary", known.target_id))
    assert found.filter(batch=waiting).count() == 1
    assert found.count() == 2


def test_values_of_finished_imports_are_cleared(people: MemoryTarget, staff: tuple[AppUser, AppUser]) -> None:
    batch = _apply(staff[1], _staged(staff[0], _person()))
    now = timezone.now() + timedelta(days=31)
    abandoned, recent = (_staged(staff[0], _person(f"B-{number}", f"Other {number}")) for number in (8, 9))
    ImportBatch.objects.filter(pk=recent.pk).update(created_at=now)
    assert batches.clear_old_rows(now=now, before=now - timedelta(days=30), held=list) == 2
    row = ImportRow.objects.get(batch=batch)
    assert (row.values, row.source_key) == ({}, "")
    assert row.target_id in people.records
    abandoned.refresh_from_db()
    assert (abandoned.status, ImportRow.objects.get(batch=abandoned).values) == ("discarded", {})
    assert ImportRow.objects.get(batch=recent).values["full_name"] == "Other 9"


@pytest.mark.production_database
@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("same_batch", [True, False])
def test_two_commits_at_once_create_each_person_once(
    people: MemoryTarget, staff: tuple[AppUser, AppUser], same_batch: bool
) -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")
    first = _staged(staff[0], _person())
    second = first if same_batch else _staged(staff[0], _person())

    def commit(index: int) -> str:
        try:
            _apply(staff[1], [first, second][index])
        except DomainError as exc:
            return exc.code
        return "applied"

    outcomes = sorted(_run_together(2, commit))
    assert outcomes == (["applied", "applied"] if same_batch else ["applied", "conflict"])
    assert len(people.records) == 1
    assert SourceIdentity.objects.count() == 1
    assert AuditEvent.objects.filter(action="import.commit").count() == 1


@pytest.mark.production_database
@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("upload_first", [True, False])
def test_an_upload_during_an_erasure_leaves_nothing_behind(
    people: MemoryTarget, staff: tuple[AppUser, AppUser], monkeypatch: pytest.MonkeyPatch, upload_first: bool
) -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")
    _apply(staff[1], _staged(staff[0], _person()))
    person = Subject("beneficiary", SourceIdentity.objects.get().target_id)
    batch = batches.create_batch(staff[0], "beneficiary", SOURCE, now=timezone.now())
    first_holds_its_locks = threading.Event()
    clean = batches._row_digest

    def slow_digest(*args: Any) -> str:
        first_holds_its_locks.set()
        time.sleep(1)
        return clean(*args)

    if upload_first:
        monkeypatch.setattr(batches, "_row_digest", slow_digest)

    def act(index: int) -> str:
        if index == 0:
            if not upload_first:
                first_holds_its_locks.wait(10)
            try:
                batches.add_rows(staff[0], batch.pk, [_person()], now=timezone.now())
            except ValidationError:
                return "refused"
            return "stored"
        if upload_first:
            first_holds_its_locks.wait(10)
        with rls_transaction(SYSTEM_CONTEXT):
            registry.erase(person)
            if not upload_first:
                first_holds_its_locks.set()
                time.sleep(1)
        return "erased"

    assert sorted(_run_together(2, act)) == ["erased", "stored" if upload_first else "refused"]
    assert not ImportRow.objects.exclude(source_key="").exists()

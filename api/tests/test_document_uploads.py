"""Registering and sending files: what is refused, before how many bytes, and what other people can see."""

from __future__ import annotations

import io
import uuid
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from django.utils import timezone

from apps.documents.domain.errors import (
    FileTooLargeError,
    IncompleteUploadError,
    LengthRequiredError,
    UploadConflictError,
)
from apps.documents.domain.kinds import MAX_UPLOAD_BYTES
from apps.documents.models import Document
from apps.documents.services import uploads
from apps.documents.services.subjects import SubjectScope, move_subject
from apps.filestore.models import DiscardedObject
from apps.filestore.storage import ObjectStorage, StorageError, object_storage
from apps.identity.api import decorators
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant
from apps.identity.services.compartments import bound_compartment
from apps.platform.domain.errors import PermissionDeniedError
from apps.platform.models import AuditEvent
from apps.platform.services.ratelimit import check_rate_limit
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import grant, register_scope, sign_in
from tests.file_samples import plain_pdf
from tests.file_world import Records, records, register, send, stored_document

pytestmark = pytest.mark.django_db
MakeUser = Callable[..., AppUser]


@pytest.fixture
def known() -> Iterator[Records]:
    with records() as world:
        yield world


def _files(folder: Path) -> list[Path]:
    return [path for path in folder.rglob("*") if path.is_file()]


def test_an_accepted_file_waits_in_quarantine(make_user: MakeUser, private_files: Path) -> None:
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    created = register(client, file_name="../../Term 1 <report>.pdf.exe")
    assert created.status_code == 201
    assert created.json()["file_name"] == "Term 1 -report-.pdf"
    sent = send(client, created.json()["id"], plain_pdf())
    assert (sent.status_code, sent.json()["status"]) == (202, "queued")
    document = stored_document(created.json()["id"])
    assert document.quarantine_key.startswith("quarantine/")
    assert document.output_key == ""
    assert _files(private_files) == [private_files / document.quarantine_key]
    with rls_transaction(SYSTEM_CONTEXT):
        event = AuditEvent.objects.get(action="document.upload")
    assert event.metadata == {"size": len(plain_pdf())}


@pytest.mark.parametrize(
    ("header", "error"),
    [
        ("", LengthRequiredError),
        ("abc", LengthRequiredError),
        ("-5", LengthRequiredError),
        ("1e3", LengthRequiredError),
        ("٣", LengthRequiredError),
        ("0", IncompleteUploadError),
        (str(MAX_UPLOAD_BYTES + 1), FileTooLargeError),
        ("9" * 5000, FileTooLargeError),
    ],
)
def test_the_declared_size_decides_before_anything_is_read(header: str, error: type[Exception]) -> None:
    with pytest.raises(error):
        uploads.declared_size(header)
    assert uploads.declared_size(str(MAX_UPLOAD_BYTES)) == MAX_UPLOAD_BYTES


class _Body:
    """A request body that counts what is read from it and never ends."""

    def __init__(self, content: bytes, *, endless: bool = False) -> None:
        self._stream = io.BytesIO(content)
        self._endless = endless
        self.taken = 0

    def read(self, size: int, /) -> bytes:
        data = self._stream.read(size) or (b"\0" * size if self._endless else b"")
        self.taken += len(data)
        return data


def _document(make_user: MakeUser) -> tuple[AppUser, uuid.UUID]:
    user = make_user(Role.RECORDS_STEWARD)
    return user, uuid.UUID(register(sign_in(user)).json()["id"])


def test_a_body_larger_than_declared_is_refused_without_reading_it_all(
    make_user: MakeUser, private_files: Path
) -> None:
    user, document_id = _document(make_user)
    body = _Body(plain_pdf(), endless=True)
    with pytest.raises(IncompleteUploadError):
        uploads.receive_file(user, document_id, body, 1000)
    assert body.taken < 200_000
    assert _files(private_files) == []
    assert stored_document(document_id).status == Document.Status.AWAITING_UPLOAD


def test_a_body_shorter_than_declared_is_refused_and_can_be_sent_again(make_user: MakeUser) -> None:
    user, document_id = _document(make_user)
    with pytest.raises(IncompleteUploadError):
        uploads.receive_file(user, document_id, _Body(plain_pdf()[:-1]), len(plain_pdf()))
    again = uploads.receive_file(user, document_id, _Body(plain_pdf()), len(plain_pdf()))
    assert again.status == Document.Status.QUEUED


def test_an_upload_that_drags_on_is_stopped(make_user: MakeUser) -> None:
    user, document_id = _document(make_user)
    times = iter([0.0, *([uploads.UPLOAD_SECONDS + 1.0] * 10)])
    content = plain_pdf() + b" " * 200_000
    with pytest.raises(IncompleteUploadError, match="too long"):
        uploads.receive_file(user, document_id, _Body(content), len(content), clock=lambda: next(times))


def test_an_unknown_file_type_is_refused_from_its_first_bytes(make_user: MakeUser, private_files: Path) -> None:
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    document_id = register(client).json()["id"]
    refused = send(client, document_id, b"<svg xmlns='http://www.w3.org/2000/svg'/>")
    assert (refused.status_code, refused.json()["error"]["code"]) == (415, "unsupported_file")
    assert _files(private_files) == []
    wrong = client.put(f"/api/v1/documents/{document_id}/content", plain_pdf(), content_type="application/pdf")
    assert wrong.status_code == 415


def test_a_missing_length_is_a_411(make_user: MakeUser) -> None:
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    document_id = register(client).json()["id"]
    response = send(client, document_id, plain_pdf(), CONTENT_LENGTH="")
    assert (response.status_code, response.json()["error"]["code"]) == (411, "length_required")


def test_the_json_limit_still_holds_everywhere_else(make_user: MakeUser) -> None:
    response = register(sign_in(make_user(Role.RECORDS_STEWARD)), file_name="x" * 70_000)
    assert response.status_code == 400


def test_an_upload_needs_the_csrf_token(make_user: MakeUser) -> None:
    client = sign_in(make_user(Role.RECORDS_STEWARD), csrf=True)
    assert send(client, uuid.uuid4(), plain_pdf()).status_code == 403


def test_a_file_can_be_sent_only_once(make_user: MakeUser) -> None:
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    document_id = register(client).json()["id"]
    assert send(client, document_id, plain_pdf()).status_code == 202
    assert send(client, document_id, plain_pdf()).status_code == 409


def test_an_abandoned_upload_can_be_taken_over_and_then_loses(make_user: MakeUser) -> None:
    user, document_id = _document(make_user)
    first = uploads._start(user, document_id, timezone.now())
    with pytest.raises(UploadConflictError):
        uploads.receive_file(user, document_id, _Body(plain_pdf()), len(plain_pdf()))
    with rls_transaction(SYSTEM_CONTEXT):
        Document.objects.filter(pk=document_id).update(upload_started_at=timezone.now() - timedelta(minutes=11))
    second = uploads.receive_file(user, document_id, _Body(plain_pdf()), len(plain_pdf()))
    stored = object_storage().put(first.quarantine_key, [plain_pdf()], "application/octet-stream")
    with bound_compartment(user), pytest.raises(UploadConflictError):
        uploads._finish(user, first, stored, timezone.now())
    assert stored_document(document_id).quarantine_key == second.quarantine_key != first.quarantine_key
    with rls_transaction(SYSTEM_CONTEXT):
        assert DiscardedObject.objects.filter(key=first.quarantine_key).exists()


def test_access_lost_while_the_file_arrives_refuses_it(make_user: MakeUser) -> None:
    user, document_id = _document(make_user)

    class Revoking(_Body):
        def read(self, size: int, /) -> bytes:
            with rls_transaction(SYSTEM_CONTEXT):
                RoleGrant.objects.filter(user=user).update(revoked_at=timezone.now())
            return super().read(size)

    with pytest.raises(PermissionDeniedError):
        uploads.receive_file(user, document_id, Revoking(plain_pdf()), len(plain_pdf()))
    assert stored_document(document_id).status == Document.Status.AWAITING_UPLOAD


class _Broken:
    def put(self, *args: Any) -> Any:
        raise StorageError("down")

    def open(self, key: str) -> Any:
        raise StorageError("down")

    def delete(self, key: str) -> None:
        raise StorageError("down")

    def undelete(self, key: str) -> bool:
        raise StorageError("down")


def test_a_storage_outage_is_a_503_and_leaves_the_document_ready_to_retry(
    make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    document_id = register(client).json()["id"]
    broken: ObjectStorage = _Broken()
    monkeypatch.setattr(uploads, "object_storage", lambda: broken)
    assert send(client, document_id, plain_pdf()).status_code == 503
    assert stored_document(document_id).status == Document.Status.AWAITING_UPLOAD


def test_someone_elses_document_looks_like_none_at_all(make_user: MakeUser) -> None:
    school, other = register_scope(ScopeType.SCHOOL, "Alpha High"), register_scope(ScopeType.SCHOOL, "Beta High")
    owner, stranger = make_user(), make_user()
    grant(owner, Role.SCHOOL_LIAISON, ScopeType.SCHOOL, scope_id=school.pk, scope_ref="Alpha High")
    grant(stranger, Role.SCHOOL_LIAISON, ScopeType.SCHOOL, scope_id=other.pk, scope_ref="Beta High")
    created = register(sign_in(owner), scope_type="SCHOOL", scope_id=str(school.pk))
    assert created.status_code == 201
    client = sign_in(stranger)
    real, invented = created.json()["id"], uuid.uuid4()
    answers = [client.get(f"/api/v1/documents/{document_id}") for document_id in (real, invented)]
    answers += [
        client.post(f"/api/v1/documents/{document_id}/download-tokens", {}, content_type="application/json")
        for document_id in (real, invented)
    ]
    assert [answer.status_code for answer in answers] == [404] * 4
    assert all(answer.json()["error"] == answers[0].json()["error"] for answer in answers)
    assert send(client, created.json()["id"], plain_pdf()).status_code == 404
    assert register(client, scope_type="SCHOOL", scope_id=str(school.pk)).status_code == 403


def test_a_safeguarding_file_needs_safeguarding_clearance(make_user: MakeUser) -> None:
    ordinary, cleared = make_user(Role.RECORDS_STEWARD), make_user()
    grant(cleared, Role.SAFEGUARDING_FOCAL_POINT, sensitivity_tier="safeguarding", has_safeguarding_grant=True)
    created = register(sign_in(cleared), purpose="support_case")
    assert created.status_code == 201
    client = sign_in(ordinary)
    assert register(client, purpose="support_case").status_code == 403
    assert client.get(f"/api/v1/documents/{created.json()['id']}").status_code == 404
    listing = "/api/v1/documents?purpose=support_case&scope_type=ORGANIZATION"
    assert client.get(listing).status_code == 403
    assert [item["id"] for item in sign_in(cleared).get(listing).json()["items"]] == [created.json()["id"]]


def test_a_file_follows_its_record_to_another_school(make_user: MakeUser, known: Records) -> None:
    school, other = register_scope(ScopeType.SCHOOL, "Alpha High"), register_scope(ScopeType.SCHOOL, "Beta High")
    before, after = make_user(), make_user()
    grant(before, Role.SCHOOL_LIAISON, ScopeType.SCHOOL, scope_id=school.pk, scope_ref="Alpha High")
    grant(after, Role.SCHOOL_LIAISON, ScopeType.SCHOOL, scope_id=other.pk, scope_ref="Beta High")
    record = known.add(ScopeType.SCHOOL, school.pk)
    fields = {"subject_type": "test_record", "subject_id": str(record), "scope_type": None}
    old, new = sign_in(before), sign_in(after)
    created = register(old, **fields)
    assert (created.status_code, created.json()["scope_id"]) == (201, str(school.pk))
    assert register(new, **fields).status_code == 404
    address = f"/api/v1/documents/{created.json()['id']}"
    listing = f"/api/v1/documents?purpose=report_card&subject_type=test_record&subject_id={record}"
    assert [item["id"] for item in old.get(listing).json()["items"]] == [created.json()["id"]]

    known.scopes[record] = SubjectScope(ScopeType.SCHOOL, other.pk)
    assert (old.get(address).status_code, new.get(address).status_code) == (404, 404)
    with rls_transaction(SYSTEM_CONTEXT):
        assert move_subject("test_record", record, known.scopes[record]) == 1
    assert (old.get(address).status_code, new.get(address).status_code) == (404, 200)
    assert old.get(listing).status_code == 404


def test_a_record_and_a_scope_cannot_both_be_named(make_user: MakeUser, known: Records) -> None:
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    record = known.add(ScopeType.ORGANIZATION, None)
    assert register(client, subject_type="test_record", subject_id=str(record)).status_code == 400
    assert register(client, scope_type=None).status_code == 400
    unknown = register(client, scope_type=None, subject_type="nothing", subject_id=str(record))
    assert unknown.status_code == 404


def test_a_record_accepts_only_its_own_purposes(make_user: MakeUser, known: Records) -> None:
    cleared = make_user()
    grant(cleared, Role.SAFEGUARDING_FOCAL_POINT, sensitivity_tier="safeguarding", has_safeguarding_grant=True)
    record = known.add(ScopeType.ORGANIZATION, None)
    fields = {"subject_type": "test_record", "scope_type": None, "purpose": "support_case"}
    client = sign_in(cleared)
    refused = register(client, subject_id=str(record), **fields)
    missing = register(client, subject_id=str(uuid.uuid4()), **fields)
    assert (refused.status_code, missing.status_code) == (404, 404)
    assert refused.json()["error"] == missing.json()["error"]


@pytest.mark.parametrize(
    "scope",
    [{"scope_type": "EVENT"}, {"scope_type": "SCHOOL"}, {"scope_type": "ORGANIZATION", "scope_id": str(uuid.uuid4())}],
)
def test_a_scope_must_be_named_completely(make_user: MakeUser, scope: dict[str, str]) -> None:
    assert register(sign_in(make_user(Role.RECORDS_STEWARD)), **scope).status_code == 400


def test_a_record_that_moves_while_a_file_is_registered_refuses_it(
    make_user: MakeUser, known: Records, monkeypatch: pytest.MonkeyPatch
) -> None:
    school = register_scope(ScopeType.SCHOOL, "Alpha High")
    record = known.add(ScopeType.ORGANIZATION, None)

    def move(subject_type: str, subject_id: uuid.UUID) -> None:
        known.scopes[subject_id] = SubjectScope(ScopeType.SCHOOL, school.pk)

    monkeypatch.setattr(uploads, "hold_subject", move)
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    answer = register(client, subject_type="test_record", subject_id=str(record), scope_type=None)
    assert answer.status_code == 409
    with rls_transaction(SYSTEM_CONTEXT):
        assert not Document.objects.exists()


def test_a_file_survives_when_only_the_reply_to_its_acceptance_is_lost(
    make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = make_user(Role.RECORDS_STEWARD)
    document_id = uuid.UUID(register(sign_in(owner)).json()["id"])
    finish = uploads._finish

    def finish_and_lose_the_reply(*args: Any) -> None:
        finish(*args)
        raise OSError("connection lost")

    monkeypatch.setattr(uploads, "_finish", finish_and_lose_the_reply)
    with pytest.raises(OSError, match="connection lost"):
        uploads.receive_file(owner, document_id, io.BytesIO(plain_pdf()), len(plain_pdf()))
    document = stored_document(document_id)
    assert document.status == "queued"
    with object_storage().open(document.quarantine_key) as stream:
        assert stream.read() == plain_pdf()
    with rls_transaction(SYSTEM_CONTEXT):
        assert not DiscardedObject.objects.filter(removed=False).exists()


def test_refused_registrations_count_towards_the_limit(
    make_user: MakeUser, known: Records, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(decorators, "check_rate_limit", lambda key, limit, window: check_rate_limit(key, 2, window))
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    fields = {"subject_type": "test_record", "scope_type": None}
    answers = [register(client, **fields, subject_id=str(uuid.uuid4())).status_code for _ in range(3)]
    assert answers == [404, 404, 429]

"""Erasing a person: their files go, stored copies included, and no export that may name them stays open."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Iterator
from datetime import timedelta
from pathlib import Path
from typing import BinaryIO

import pytest
from django.core.management import call_command
from django.test import Client
from django.utils import timezone

from apps.documents.domain.errors import UploadConflictError
from apps.documents.models import Document, DownloadToken
from apps.documents.services import processing, uploads
from apps.documents.services.erasure import erase_files
from apps.documents.services.scanning import MarkerScanner, ScanVerdict
from apps.exports.models import Export, ExportRows
from apps.exports.services import generation
from apps.exports.services.erasure import withdraw_personal_exports
from apps.filestore.models import DiscardedObject
from apps.filestore.storage import StoredObject, object_storage
from apps.filestore.worker import sweep_discarded
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser
from apps.platform.services.personal_data import Subject, registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import grant, post, sign_in
from tests.file_samples import plain_pdf
from tests.file_world import People, Records, people, records, register, send

pytestmark = pytest.mark.django_db
MakeUser = Callable[..., AppUser]


@pytest.fixture
def known() -> Iterator[Records]:
    with records() as found:
        yield found


@pytest.fixture
def dataset() -> Iterator[People]:
    with people() as rows:
        yield rows


def _files(folder: Path) -> list[Path]:
    return [path for path in folder.rglob("*") if path.is_file()]


def _add(client: Client, record: uuid.UUID) -> str:
    created = register(client, subject_type="test_record", subject_id=str(record), scope_type=None)
    assert created.status_code == 201
    return str(created.json()["id"])


def _erase(*subjects: uuid.UUID) -> int:
    with rls_transaction(SYSTEM_CONTEXT):
        return erase_files(subjects, now=timezone.now())


def _withdraw() -> int:
    with rls_transaction(SYSTEM_CONTEXT):
        return withdraw_personal_exports(now=timezone.now())


def test_a_persons_files_go_and_other_files_stay(make_user: MakeUser, known: Records, private_files: Path) -> None:
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    person, other = (known.add(ScopeType.ORGANIZATION, None) for _ in range(2))
    checked, waiting, kept = _add(client, person), _add(client, person), _add(client, other)
    for document in (checked, kept):
        assert send(client, document, plain_pdf()).status_code == 202
    call_command("process_files", "--once")
    assert post(client, f"/api/v1/documents/{checked}/download-tokens", {}).status_code == 201
    assert send(client, waiting, plain_pdf()).status_code == 202
    assert len(_files(private_files)) == 3

    assert _erase(person, person) == 2
    sweep_discarded(timezone.now())
    assert len(_files(private_files)) == 1
    assert [client.get(f"/api/v1/documents/{d}").status_code for d in (checked, waiting, kept)] == [404, 404, 200]
    with rls_transaction(SYSTEM_CONTEXT):
        assert not DownloadToken.objects.exists()
        assert not DiscardedObject.objects.filter(removed=False).exists()
    assert _erase(person) == 0


def test_erasing_a_person_takes_their_files_and_every_personal_export(
    make_user: MakeUser, known: Records, dataset: People, private_files: Path
) -> None:
    dataset.fill(1)
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    person, about_them, other = (known.add(ScopeType.ORGANIZATION, None) for _ in range(3))
    kept = [_add(client, record) for record in (person, about_them, other)][-1]
    export = _ask(client)
    with rls_transaction(SYSTEM_CONTEXT):
        counts = registry.erase(Subject("beneficiary", person, records=frozenset({about_them})))
        assert [str(pk) for pk in Document.objects.values_list("pk", flat=True)] == [kept]
    assert (counts["documents.Document"], counts["exports.Export"]) == (2, 1)
    assert client.get(f"/api/v1/exports/{export}").json()["status"] == "expired"


def test_a_file_erased_while_it_is_checked_is_never_published(
    make_user: MakeUser, known: Records, private_files: Path
) -> None:
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    person = known.add(ScopeType.ORGANIZATION, None)
    assert send(client, _add(client, person), plain_pdf()).status_code == 202

    class ErasedMeanwhile(MarkerScanner):
        def scan(self, stream: BinaryIO) -> ScanVerdict:
            assert _erase(person) == 1
            sweep_discarded(timezone.now())
            return super().scan(stream)

    assert processing.process_next(timezone.now(), scanner=ErasedMeanwhile())
    with rls_transaction(SYSTEM_CONTEXT):
        assert not Document.objects.exists()
    # The copy written after the erasure is still listed, so it goes too.
    assert len(_files(private_files)) == 1
    sweep_discarded(timezone.now() + timedelta(hours=2))
    assert _files(private_files) == []


def test_a_file_erased_while_it_arrives_is_refused(make_user: MakeUser, known: Records, private_files: Path) -> None:
    owner = make_user(Role.RECORDS_STEWARD)
    person = known.add(ScopeType.ORGANIZATION, None)
    document = _add(sign_in(owner), person)
    content = plain_pdf()

    class ErasedMeanwhile:
        sent = False

        def read(self, size: int = -1) -> bytes:
            if self.sent:
                return b""
            self.sent = True
            assert _erase(person) == 1
            return content

    with pytest.raises(UploadConflictError):
        uploads.receive_file(owner, uuid.UUID(document), ErasedMeanwhile(), len(content))
    sweep_discarded(timezone.now() + timedelta(hours=1))
    assert _files(private_files) == []


def _ask(client: Client, **fields: object) -> str:
    body = {"dataset": "test-people", "format": "csv", "purpose": "Annual report to the board", **fields}
    created = post(client, "/api/v1/exports", body)
    assert created.status_code == 201
    return str(created.json()["id"])


def test_every_live_export_with_personal_records_ends(
    make_user: MakeUser, dataset: People, private_files: Path
) -> None:
    dataset.fill(1)
    user = make_user()
    grant(user, Role.RECORDS_STEWARD, sensitivity_tier="safeguarding", has_safeguarding_grant=True)
    client = sign_in(user)
    ready = _ask(client)
    call_command("process_files", "--once")
    held, queued = _ask(client, columns=["name", "health"]), _ask(client)
    statuses = [client.get(f"/api/v1/exports/{e}").json()["status"] for e in (ready, held, queued)]
    assert statuses == ["ready", "awaiting_approval", "queued"]

    assert _withdraw() == 3
    for export in (ready, held, queued):
        assert client.get(f"/api/v1/exports/{export}").json()["status"] == "expired"
    assert post(client, f"/api/v1/exports/{ready}/download", {}).status_code == 409
    sweep_discarded(timezone.now())
    assert _files(private_files) == []
    with rls_transaction(SYSTEM_CONTEXT):
        assert not ExportRows.objects.exists()
    assert _withdraw() == 0


def test_an_export_withdrawn_while_it_is_written_leaves_no_file(
    make_user: MakeUser, dataset: People, private_files: Path
) -> None:
    dataset.fill(1)
    export = _ask(sign_in(make_user(Role.RECORDS_STEWARD)))

    class WithdrawnMeanwhile:
        def put(self, key: str, chunks: Iterable[bytes], content_type: str) -> StoredObject:
            assert _withdraw() == 1
            sweep_discarded(timezone.now())
            return object_storage().put(key, chunks, content_type)

    assert generation.process_next(timezone.now(), storage=WithdrawnMeanwhile())  # type: ignore[arg-type]
    with rls_transaction(SYSTEM_CONTEXT):
        assert Export.objects.get(pk=export).status == "expired"
    assert len(_files(private_files)) == 1
    sweep_discarded(timezone.now() + timedelta(hours=2))
    assert _files(private_files) == []

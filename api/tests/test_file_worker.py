"""The background worker: no verdict means no release, a crash is retried, and nothing is left behind."""

from __future__ import annotations

import os
import socket
import struct
import tempfile
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, BinaryIO

import pytest
from django.core.management import call_command
from django.db import DatabaseError, connection
from django.utils import timezone

from apps.documents.models import Document
from apps.documents.rebuild.runner import RebuildFailedError
from apps.documents.services import processing
from apps.documents.services.scanning import (
    MARKER,
    MarkerScanner,
    NetworkScanner,
    ScannerUnavailableError,
    ScanVerdict,
)
from apps.filestore import worker
from apps.filestore.holds import SWEEP_LEASE
from apps.filestore.models import LEASE, MAX_ATTEMPTS, OUTAGE_PATIENCE, OUTAGE_RETRY, DiscardedObject
from apps.filestore.storage import ObjectMissingError, StorageError, object_storage
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.platform.models import AuditEvent
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.services.legal_holds import place_hold
from tests.concurrency import together
from tests.conftest import sign_in
from tests.file_samples import photo_with_metadata, plain_pdf, protected_pdf
from tests.file_world import register, send, stored_document

MakeUser = Callable[..., AppUser]


def _queued(make_user: MakeUser, content: bytes) -> uuid.UUID:
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    document_id = register(client).json()["id"]
    assert send(client, document_id, content).status_code == 202
    return uuid.UUID(document_id)


def _files(folder: Path) -> list[str]:
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file())


class _Unavailable:
    def scan(self, stream: BinaryIO) -> ScanVerdict:
        raise ScannerUnavailableError("down")


@pytest.mark.django_db
def test_a_clean_photo_becomes_available_and_its_original_is_removed(make_user: MakeUser, private_files: Path) -> None:
    content = photo_with_metadata()
    document_id = _queued(make_user, content)
    call_command("process_files", "--once")
    document = stored_document(document_id)
    assert (document.status, document.kind, document.quarantine_key) == ("available", "jpeg", "")
    assert _files(private_files) == [document.output_key]
    with object_storage().open(document.output_key) as stream:
        assert stream.read() != content
    with rls_transaction(SYSTEM_CONTEXT):
        actions = list(AuditEvent.objects.order_by("sequence").values_list("action", flat=True))
        assert not DiscardedObject.objects.filter(removed=False).exists()
    assert [action for action in actions if action.startswith("document.")] == [
        "document.register",
        "document.upload",
        "document.publish",
    ]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("content", "refusal"),
    [(plain_pdf() + MARKER, "malware_found"), (protected_pdf(), "password_protected")],
)
def test_a_refused_file_is_gone_and_says_why(
    make_user: MakeUser, private_files: Path, content: bytes, refusal: str
) -> None:
    document_id = _queued(make_user, content)
    call_command("process_files", "--once")
    document = stored_document(document_id)
    assert (document.status, document.refusal, document.output_key) == ("rejected", refusal, "")
    assert _files(private_files) == []


@pytest.mark.django_db
def test_without_a_scanner_a_file_waits_and_is_never_released(make_user: MakeUser) -> None:
    document_id = _queued(make_user, plain_pdf())
    now = timezone.now()
    for _ in range(MAX_ATTEMPTS + 2):
        assert processing.process_next(now, scanner=_Unavailable())
        now += OUTAGE_RETRY + timedelta(seconds=30)
        document = stored_document(document_id)
        assert (document.status, document.output_key, document.attempts) == ("queued", "", 0)
    with rls_transaction(SYSTEM_CONTEXT):
        Document.objects.filter(pk=document_id).update(waiting_since=timezone.now() - OUTAGE_PATIENCE)
    assert processing.process_next(now, scanner=_Unavailable())
    document = stored_document(document_id)
    assert (document.status, document.output_key, document.quarantine_key) == ("failed", "", "")


@pytest.mark.django_db
def test_the_development_scanner_refuses_to_work_in_production(settings: Any, tmp_path: Path) -> None:
    settings.ENVIRONMENT_NAME = "production"
    sample = tmp_path / "sample"
    sample.write_bytes(plain_pdf())
    with sample.open("rb") as stream, pytest.raises(ScannerUnavailableError):
        MarkerScanner().scan(stream)


@contextmanager
def _daemon(reply: bytes) -> Iterator[tuple[int, list[bytes]]]:
    """A scanning daemon that understands the length-prefixed protocol and answers ``reply``."""
    received: list[bytes] = []
    listener = socket.create_server(("127.0.0.1", 0))

    def exactly(connection: socket.socket, size: int) -> bytes:
        data = b""
        while len(data) < size and (more := connection.recv(size - len(data))):
            data += more
        return data

    def serve() -> None:
        connection, _ = listener.accept()
        with connection:
            assert exactly(connection, 10) == b"zINSTREAM\0"
            content = b""
            while size := struct.unpack("!L", exactly(connection, 4))[0]:
                content += exactly(connection, size)
            received.append(content)
            connection.sendall(reply)

    thread = threading.Thread(target=serve)
    thread.start()
    try:
        yield listener.getsockname()[1], received
    finally:
        thread.join(timeout=10)
        listener.close()


@pytest.mark.parametrize(
    ("reply", "verdict"),
    [
        (b"stream: OK\0", ScanVerdict()),
        (b"stream: Sample.Threat FOUND\0", ScanVerdict("Sample.Threat")),
        (
            b"stream: Heuristics.Limits.Exceeded.MaxFileSize FOUND\0",
            ScanVerdict("Heuristics.Limits.Exceeded.MaxFileSize"),
        ),
        (b"INSTREAM size limit exceeded. ERROR\0", None),
        (b"stream: OK, probably\0", None),
        (b"", None),
    ],
)
def test_only_a_clear_answer_from_the_scanner_counts(tmp_path: Path, reply: bytes, verdict: ScanVerdict | None) -> None:
    sample = tmp_path / "sample"
    sample.write_bytes(plain_pdf() * 300)
    with _daemon(reply) as (port, received), sample.open("rb") as stream:
        scanner = NetworkScanner("127.0.0.1", port, timeout=5)
        if verdict is None:
            with pytest.raises(ScannerUnavailableError):
                scanner.scan(stream)
        else:
            assert scanner.scan(stream) == verdict
    assert received == [sample.read_bytes()]


def test_an_unreachable_or_unnamed_scanner_is_unavailable(tmp_path: Path) -> None:
    sample = tmp_path / "sample"
    sample.write_bytes(b"x")
    with socket.create_server(("127.0.0.1", 0)) as listener:
        closed = listener.getsockname()[1]
    for scanner in (NetworkScanner("", 3310), NetworkScanner("127.0.0.1", closed, timeout=1)):
        with sample.open("rb") as stream, pytest.raises(ScannerUnavailableError):
            scanner.scan(stream)


def _claim(now: datetime) -> Document:
    with rls_transaction(SYSTEM_CONTEXT):
        job = Document.claim(now)
    assert job is not None
    return job


@pytest.mark.django_db
def test_work_a_dead_worker_left_is_picked_up_when_its_lease_ends(make_user: MakeUser, private_files: Path) -> None:
    document_id = _queued(make_user, plain_pdf())
    now = timezone.now()
    lost = _claim(now)
    object_storage().put(lost.output_key, [plain_pdf()], "application/pdf")
    assert not processing.process_next(now + LEASE - timedelta(seconds=1))
    assert processing.process_next(now + LEASE)
    document = stored_document(document_id)
    assert (document.status, document.attempts) == ("available", 2)
    assert document.output_key != lost.output_key
    worker.sweep_discarded(now + timedelta(hours=2))
    assert _files(private_files) == [document.output_key]


@pytest.mark.django_db
def test_a_late_worker_cannot_overwrite_the_result_of_its_successor(make_user: MakeUser) -> None:
    document_id = _queued(make_user, plain_pdf())
    now = timezone.now()
    late = _claim(now)
    assert processing.process_next(now + LEASE)
    before = stored_document(document_id)
    processing._finish(late, "document.reject", "denied", lambda current, at: pytest.fail("the lease had passed"))
    assert stored_document(document_id).output_key == before.output_key


@pytest.mark.django_db
def test_a_file_that_keeps_killing_its_worker_is_given_up(make_user: MakeUser) -> None:
    document_id = _queued(make_user, plain_pdf())
    now = timezone.now()
    for _ in range(MAX_ATTEMPTS):
        _claim(now)
        now += LEASE
    assert processing.process_next(now)
    document = stored_document(document_id)
    assert (document.status, document.quarantine_key, document.output_key) == ("failed", "", "")
    assert not processing.process_next(now + timedelta(days=1))


@pytest.mark.django_db
@pytest.mark.parametrize("failure", [ObjectMissingError("gone"), RebuildFailedError("killed")])
def test_a_failing_file_is_retried_later_and_only_so_often(
    make_user: MakeUser, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    document_id = _queued(make_user, plain_pdf())

    def fail(*args: object) -> None:
        raise failure

    monkeypatch.setattr(processing, "_check", fail)
    now = timezone.now()
    assert processing.process_next(now)
    assert not processing.process_next(now)
    for _ in range(MAX_ATTEMPTS):
        now += timedelta(hours=2)
        processing.process_next(now)
    assert stored_document(document_id).status == "failed"


@pytest.mark.django_db
@pytest.mark.parametrize("failure", [StorageError("down"), OSError("disk full")])
def test_an_outage_never_costs_a_file_its_original(
    make_user: MakeUser, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    document_id = _queued(make_user, plain_pdf())
    now = timezone.now()
    # The worker itself was off for days, which says nothing about how long the store has been down.
    with rls_transaction(SYSTEM_CONTEXT):
        Document.objects.filter(pk=document_id).update(queued_at=now - timedelta(days=5))

    def fail(*args: object) -> None:
        raise failure

    with monkeypatch.context() as patched:
        patched.setattr(processing, "_check", fail)
        for _ in range(MAX_ATTEMPTS * 4):
            assert processing.process_next(now)
            now += timedelta(hours=1)
    assert stored_document(document_id).quarantine_key
    assert processing.process_next(now)
    assert stored_document(document_id).status == "available"


@pytest.mark.django_db
def test_an_interrupted_upload_is_cleared_away(make_user: MakeUser, private_files: Path) -> None:
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    document_id = register(client).json()["id"]
    now = timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        document = Document.objects.get(pk=document_id)
        document.start_upload(now)
    object_storage().put(document.quarantine_key, [plain_pdf()], "application/octet-stream")
    worker.housekeeping(now + timedelta(minutes=5))
    assert _files(private_files) == [document.quarantine_key]
    worker.housekeeping(now + timedelta(hours=1))
    assert _files(private_files) == []
    assert stored_document(document_id).status == "awaiting_upload"
    assert send(client, document_id, plain_pdf()).status_code == 202


def test_a_killed_worker_s_copies_are_removed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    now = timezone.now()
    old, recent, other = (tmp_path / name for name in ("benems-file-check-old", "benems-file-check-new", "something"))
    for folder, hours in ((old, 2), (recent, 0), (other, 2)):
        folder.mkdir()
        (folder / "original").write_bytes(b"x")
        moment = (now - timedelta(hours=hours)).timestamp()
        os.utime(folder, (moment, moment))
    processing.remove_old_work(now)
    assert (old.exists(), recent.exists(), other.exists()) == (False, True, True)


@pytest.mark.django_db
def test_one_failing_chore_does_not_stop_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    done: list[str] = []

    def broken(now: datetime) -> None:
        raise DatabaseError("lost")

    monkeypatch.setattr(worker, "_chores", {"broken": broken, "next": lambda now: done.append("next")})
    with rls_transaction(SYSTEM_CONTEXT):
        DiscardedObject.add(f"clean/{uuid.uuid4()}", timezone.now())
    worker.housekeeping(timezone.now() + timedelta(seconds=1))
    assert done == ["next"]
    with rls_transaction(SYSTEM_CONTEXT):
        assert not DiscardedObject.objects.filter(removed=False).exists()


@pytest.mark.django_db
def test_a_round_of_deleting_ends_early_while_the_store_is_down() -> None:
    now = timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        for _ in range(10):
            DiscardedObject.add(f"clean/{uuid.uuid4()}", now)
    tried: list[str] = []

    class Down:
        def put(self, key: str, chunks: object, content_type: str) -> Any: ...

        def open(self, key: str) -> Any: ...

        def delete(self, key: str) -> None:
            tried.append(key)
            raise StorageError("down")

        def undelete(self, key: str) -> Any: ...

    assert worker.sweep_discarded(now, Down()) == 0
    assert len(tried) == 3
    # The store may still carry out what it was asked, so only the files it was not asked about are free at once.
    assert worker.sweep_discarded(now, Down()) == 0
    assert len(tried) == len(set(tried)) == 6


@pytest.mark.django_db
def test_an_object_that_cannot_be_deleted_stays_listed(private_files: Path) -> None:
    now = timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        DiscardedObject.add(f"clean/{uuid.uuid4()}", now)
        DiscardedObject.add(f"clean/{uuid.uuid4()}", now + timedelta(hours=2))

    class Stuck:
        def put(self, key: str, chunks: object, content_type: str) -> Any: ...

        def open(self, key: str) -> Any: ...

        def delete(self, key: str) -> None:
            raise StorageError("down")

        def undelete(self, key: str) -> Any: ...

    assert worker.sweep_discarded(now, Stuck()) == 0
    assert worker.sweep_discarded(now) == 0
    assert worker.sweep_discarded(now + SWEEP_LEASE) == 1
    with rls_transaction(SYSTEM_CONTEXT):
        assert DiscardedObject.objects.filter(removed=False).count() == 1


class _Shared:
    """A store that keeps what was removed. ``before_delete`` runs once a removal is on its way."""

    def __init__(self, *keys: str) -> None:
        self.there, self.deleted = set(keys), list[str]()
        self.before_delete: Callable[[str], object] = lambda key: None

    def put(self, key: str, chunks: object, content_type: str) -> Any: ...

    def open(self, key: str) -> Any: ...

    def delete(self, key: str) -> None:
        self.before_delete(key)
        self.there.discard(key)
        self.deleted.append(key)

    def undelete(self, key: str) -> bool:
        self.there.add(key)
        return True


def _discard(count: int, now: datetime, person: uuid.UUID | None = None) -> list[str]:
    keys = [f"clean/{uuid.uuid4()}" for _ in range(count)]
    with rls_transaction(SYSTEM_CONTEXT):
        for key in keys:
            DiscardedObject.add(key, now, record_id=person)
    return keys


@pytest.mark.django_db
def test_a_held_file_survives_a_worker_that_removes_it_late_and_dies(make_user: MakeUser) -> None:
    steward, person, now = make_user(Role.RECORDS_STEWARD), make_user(), timezone.now()
    (key,) = _discard(1, now, person.pk)
    store = _Shared(key)

    def meanwhile(_: str) -> None:
        store.before_delete = lambda _: None
        place_hold(steward, "user", person.pk, "Order", now=now)
        assert worker.sweep_discarded(now + timedelta(minutes=1), store) == 0

    def die(removed: list[str], _: datetime) -> None:
        if removed:
            raise SystemExit

    store.before_delete = meanwhile
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(worker, "_confirm_removed", die)
        with pytest.raises(SystemExit):
            worker.sweep_discarded(now, store)
    assert store.there == set()
    worker.sweep_discarded(now + SWEEP_LEASE - timedelta(seconds=1), store)
    assert store.there == set()
    worker.sweep_discarded(now + SWEEP_LEASE, store)
    assert store.there == {key}
    with rls_transaction(SYSTEM_CONTEXT):
        row = DiscardedObject.objects.get(pk=key)
    assert (row.removed, row.recall, row.swept_at) == (False, False, None)
    assert worker.sweep_discarded(now + timedelta(days=30), store) == 0
    assert store.there == {key}


@pytest.mark.django_db
def test_no_removal_starts_near_the_end_of_a_lease(monkeypatch: pytest.MonkeyPatch) -> None:
    now = timezone.now()
    store = _Shared(*_discard(3, now))
    with monkeypatch.context() as patched:
        patched.setattr(worker, "_SWEEP_SECONDS", 0.0)
        assert worker.sweep_discarded(now, store) == 0
    assert store.deleted == []
    assert worker.sweep_discarded(now, store) == 3


@pytest.mark.django_db
def test_the_sweep_is_told_the_time_at_which_it_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    told: list[datetime] = []
    clock = iter([100.0, 100.0, 1000.0])
    monkeypatch.setattr(worker, "_chores", {"slow": lambda now: None})
    monkeypatch.setattr(worker, "sweep_discarded", told.append)
    monkeypatch.setattr(worker, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    now = timezone.now()
    worker.housekeeping(now)
    assert told == [now + timedelta(seconds=900)]


@pytest.mark.django_db(transaction=True)
@pytest.mark.security_race
@pytest.mark.production_database
def test_sweeps_at_the_same_time_ask_about_each_file_once_and_keep_held_ones(make_user: MakeUser) -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")
    steward, person, now = make_user(Role.RECORDS_STEWARD), make_user(), timezone.now()
    theirs, others = _discard(3, now, person.pk), _discard(20, now)
    store = _Shared(*theirs, *others)
    held_from_here, on_its_way = threading.Event(), threading.Event()

    def wait_for_the_hold(key: str) -> None:
        if key in theirs:
            on_its_way.set()
            assert held_from_here.wait(20)

    def place() -> None:
        assert on_its_way.wait(20)
        try:
            place_hold(steward, "user", person.pk, "Order", now=now)
            worker.sweep_discarded(now, store)
        finally:
            held_from_here.set()

    store.before_delete = wait_for_the_hold
    results = together(lambda: worker.sweep_discarded(now, store), lambda: worker.sweep_discarded(now, store), place)
    assert not [result for result in results if isinstance(result, Exception)], results
    worker.sweep_discarded(now, store)
    assert len(store.deleted) == len(set(store.deleted))
    assert set(others) <= set(store.deleted)
    assert store.there == set(theirs)


@pytest.mark.django_db
def test_the_oldest_waiting_file_is_reported(make_user: MakeUser) -> None:
    assert worker.oldest_wait(timezone.now()) == timedelta(0)
    _queued(make_user, plain_pdf())
    assert worker.oldest_wait(timezone.now() + timedelta(minutes=7)) >= timedelta(minutes=7)

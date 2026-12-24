"""Signed audit batches: shipping them to write-once storage and verifying a copy offline."""

from __future__ import annotations

import hashlib
import io
import json
import shutil
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import ClientError
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import Prehashed
from django.conf import LazySettings
from django.core.management import CommandError, call_command
from django.db import connection
from django.utils import timezone

from apps.detection.domain.audit_batch import KEY_PREFIX, VerificationReport, object_key, verify_batches
from apps.detection.models import AuditSeal
from apps.detection.services import audit_sealing
from apps.detection.services.audit_sealing import AuditSealingError, retain_until, ship_audit_batches
from apps.detection.services.signing import KeyServiceSigner, verifier
from apps.platform.models import AuditEvent
from apps.platform.services.audit import record_audit_event
from apps.platform.services.durable_store import FileStore, ObjectStore, StoredObjectDiffersError
from tests.test_database_security import _run_together

pytestmark = [pytest.mark.django_db]


class RepeatableSigner:
    """A key derived from its name, and signatures that are the same on every run."""

    def __init__(self, name: str = "audit-one") -> None:
        self.key_id = name
        secret = int.from_bytes(hashlib.sha256(name.encode()).digest(), "big") >> 1
        self._key = ec.derive_private_key(secret, ec.SECP256R1())

    def sign(self, message: bytes) -> bytes:
        return self._key.sign(message, ec.ECDSA(hashes.SHA256(), deterministic_signing=True))

    def public_pem(self) -> bytes:
        return self._key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )


class LockedBucket:
    """Behaves like a bucket with conditional writes. Only what the store uses is here."""

    def __init__(self) -> None:
        self.objects: dict[str, dict[str, Any]] = {}

    def put_object(self, **request: Any) -> None:
        assert request["IfNoneMatch"] == "*"
        if request["Key"] in self.objects:
            raise ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")
        self.objects[request["Key"]] = request

    def get_object(self, **request: Any) -> dict[str, Any]:
        return {"Body": io.BytesIO(self.objects[request["Key"]]["Body"])}

    def get_paginator(self, name: str) -> LockedBucket:
        assert name == "list_objects_v2"
        return self

    def paginate(self, **request: Any) -> list[dict[str, Any]]:
        keys = sorted(key for key in self.objects if key.startswith(request["Prefix"]))
        return [{"Contents": [{"Key": key} for key in keys]}, {}]


def _record(count: int) -> None:
    for number in range(count):
        record_audit_event(action="test.event", resource_type="test", outcome="success", metadata={"number": number})


@pytest.fixture
def store(tmp_path: Path) -> FileStore:
    return FileStore(tmp_path / "bucket")


def _ship(store: Any, **options: Any) -> Any:
    options.setdefault("now", timezone.now())
    options.setdefault("batch_size", 3)
    return ship_audit_batches(store, options.pop("signer", RepeatableSigner()), **options)


def _verify(store: FileStore, *signers: RepeatableSigner, head: str | None = None) -> VerificationReport:
    keys = [signer.public_pem() for signer in signers or (RepeatableSigner(),)]
    objects = [(key, store.read(key)) for key in store.keys(KEY_PREFIX)]
    return verify_batches(objects, verifier(keys), expected_heads=[head] if head else [])


def _head() -> str:
    return AuditEvent.objects.order_by("-sequence").values_list("event_hash", flat=True)[0]


def test_batches_continue_from_one_another_across_runs(store: FileStore) -> None:
    _record(7)
    assert _ship(store).batches == 3
    _record(2)
    second = _ship(store)
    assert (second.batches, second.events, second.last_sequence) == (1, 2, 9)
    report = _verify(store, head=_head())
    assert report.intact, report.problems
    assert (report.batches, report.events, report.last_sequence) == (4, 9, 9)
    assert _ship(store).batches == 0


def test_an_interrupted_run_sends_the_same_bytes_again(store: FileStore) -> None:
    _record(2)

    class Unreachable(FileStore):
        def put_once(self, key: str, body: bytes, *, retain_until: datetime | None = None) -> None:
            super().put_once(key, body, retain_until=retain_until)
            raise ConnectionError

    with pytest.raises(ConnectionError):
        _ship(Unreachable(store.root))
    assert AuditSeal.objects.get().shipped_at is None
    stored = store.read(object_key(1, 1))
    assert _ship(store, now=timezone.now() + timedelta(hours=1)).batches == 1
    assert store.read(object_key(1, 1)) == stored
    assert _verify(store).intact


def _change_event(body: bytes) -> bytes:
    head, *events = body.splitlines(keepends=True)
    return b"".join([head, events[0].replace(b"success", b"failure"), *events[1:]])


def _drop_event(body: bytes) -> bytes:
    return b"".join(body.splitlines(keepends=True)[:-1])


@pytest.mark.parametrize("tamper", [_change_event, _drop_event], ids=["changed", "dropped"])
def test_tampering_with_a_stored_batch_is_found(store: FileStore, tamper: Callable[[bytes], bytes]) -> None:
    _record(9)
    _ship(store)
    path = store.root / object_key(1, 2)
    path.write_bytes(tamper(path.read_bytes()))
    report = _verify(store)
    assert not report.intact
    assert any(object_key(1, 2) in problem and "signed manifest" in problem for problem in report.problems)


def test_a_missing_batch_is_found(store: FileStore) -> None:
    _record(9)
    _ship(store)
    (store.root / object_key(1, 2)).unlink()
    report = _verify(store)
    assert report.problems == [f"{object_key(1, 3)}: the batch before it is missing"]


def test_a_batch_counts_once_however_often_it_is_listed(store: FileStore) -> None:
    _record(6)
    _ship(store)
    once = [(key, store.read(key)) for key in store.keys(KEY_PREFIX)]
    report = verify_batches([*once, once[0]], verifier([RepeatableSigner().public_pem()]))
    assert (report.batches, report.events) == (2, 6)
    assert report.problems == [f"{once[0][0]}: the same batch is here twice"]


def test_missing_newest_batches_are_found_only_with_the_expected_head(store: FileStore) -> None:
    _record(6)
    _ship(store)
    (store.root / object_key(1, 2)).unlink()
    assert _verify(store).intact
    assert not _verify(store, head=_head()).intact


def test_batches_in_the_wrong_order_are_found(store: FileStore) -> None:
    _record(9)
    _ship(store)
    second, third = (store.root / object_key(1, number) for number in (2, 3))
    body = second.read_bytes()
    second.write_bytes(third.read_bytes())
    third.write_bytes(body)
    problems = _verify(store).problems
    assert sum("not the one it is named for" in problem for problem in problems) == 2


def test_a_batch_signed_with_another_key_is_refused_until_that_key_is_given(store: FileStore) -> None:
    _record(3)
    _ship(store)
    _record(3)
    second_key = RepeatableSigner("audit-two")
    _ship(store, signer=second_key)
    assert any("signature does not match" in problem for problem in _verify(store).problems)
    assert _verify(store, RepeatableSigner(), second_key).intact


def test_a_chain_changed_in_the_database_is_never_signed(store: FileStore, monkeypatch: pytest.MonkeyPatch) -> None:
    _record(3)
    read = audit_sealing._events

    def altered(first: int, last: int) -> list[dict[str, Any]]:
        return [{**event, "outcome": "failure"} if event["sequence"] == 2 else event for event in read(first, last)]

    monkeypatch.setattr(audit_sealing, "_events", altered)
    with pytest.raises(AuditSealingError, match="event 2 was altered"):
        _ship(store)
    assert not AuditSeal.objects.exists()
    assert not list(store.keys(""))


def test_a_restored_database_starts_a_new_lineage(store: FileStore) -> None:
    _record(3)
    _ship(store)
    _record(3)
    _ship(store)
    # What a backup taken after the first batch looks like, with different events recorded since.
    AuditSeal.objects.filter(batch_number=2).delete()
    _record(1)
    with pytest.raises(StoredObjectDiffersError):
        _ship(store, batch_size=4)
    # The refused run left a seal behind that can never be sent; this run replaces it.
    _ship(store, batch_size=4, after_restore=True)
    report = _verify(store, head=_head())
    assert report.intact, report.problems
    assert (report.restarts, report.restarts_to_explain) == ([3], [])
    assert set(report.lineage_heads) == {1, 2}


def test_batches_missing_before_a_restore_are_pointed_out(store: FileStore) -> None:
    _record(3)
    _ship(store)
    _record(3)
    _ship(store)
    lost_head = _verify(store).lineage_heads[1]
    AuditSeal.objects.filter(batch_number=2).delete()
    _record(1)
    _ship(store, batch_size=4, after_restore=True)
    earlier = AuditEvent.objects.get(sequence=2).event_hash
    complete = [(key, store.read(key)) for key in store.keys(KEY_PREFIX)]
    verify = verifier([RepeatableSigner().public_pem()])
    # An earlier report may stop before the end of its lineage; that is no sign of a missing batch.
    assert verify_batches(complete, verify, expected_heads=[_head(), lost_head, earlier]).intact
    (store.root / object_key(1, 2)).unlink()
    report = _verify(store, head=_head())
    assert report.intact, report.problems
    assert (report.restarts, report.restarts_to_explain) == ([3], [3])
    objects = [(key, store.read(key)) for key in store.keys(KEY_PREFIX)]
    # Its events were sent again after the restore, so nothing is lost.
    assert verify_batches(objects, verify, expected_heads=[_head(), lost_head]).intact
    only_in_the_lost_batch = "f" * 64
    missing = verify_batches(objects, verify, expected_heads=[_head(), only_in_the_lost_batch])
    assert missing.problems == ["an expected event is in none of these batches; some are missing"]


def test_batches_are_locked_for_seven_years() -> None:
    bucket = LockedBucket()
    now = timezone.now()
    _record(1)
    _ship(ObjectStore("audit", locked=True, client=bucket), now=now)
    stored = bucket.objects[object_key(1, 1)]
    assert stored["ObjectLockMode"] == "COMPLIANCE"
    assert stored["ObjectLockRetainUntilDate"] == retain_until(now)
    assert retain_until(now) >= now.replace(day=1).replace(year=now.year + 7)


def test_batches_are_locked_for_as_long_as_the_bucket_demands(settings: LazySettings) -> None:
    settings.AUDIT_RETENTION_DAYS = 3650
    bucket, now = LockedBucket(), timezone.now()
    _record(1)
    _ship(ObjectStore("audit", locked=True, client=bucket), now=now)
    assert bucket.objects[object_key(1, 1)]["ObjectLockRetainUntilDate"] == now + timedelta(days=3650)


def test_a_batch_delayed_by_an_outage_is_still_locked_for_the_full_time() -> None:
    bucket, sealed = LockedBucket(), timezone.now()
    _record(1)

    class Unreachable(ObjectStore):
        def put_once(self, key: str, body: bytes, *, retain_until: datetime | None = None) -> None:
            raise ConnectionError

    with pytest.raises(ConnectionError):
        _ship(Unreachable("audit", client=bucket), now=sealed)
    shipped = sealed + timedelta(days=60)
    _ship(ObjectStore("audit", locked=True, client=bucket), now=shipped)
    assert bucket.objects[object_key(1, 1)]["ObjectLockRetainUntilDate"] == retain_until(shipped)


def test_an_object_is_never_replaced(store: FileStore) -> None:
    for target in (store, ObjectStore("audit", client=LockedBucket())):
        target.put_once("a/b.json", b"one")
        target.put_once("a/b.json", b"one")
        with pytest.raises(StoredObjectDiffersError):
            target.put_once("a/b.json", b"two")
        assert target.read("a/b.json") == b"one"
        assert list(target.keys("a/")) == ["a/b.json"]
        with pytest.raises(ValueError, match="Invalid object key"):
            target.put_once("../outside", b"one")


def test_a_locked_store_refuses_an_object_without_a_retention_date() -> None:
    with pytest.raises(ValueError, match="retention date"):
        ObjectStore("audit", locked=True, client=LockedBucket()).put_once("a", b"one")


def test_the_key_service_signs_the_digest_and_keeps_the_key() -> None:
    signer = RepeatableSigner()

    class KeyService:
        def sign(self, **request: Any) -> dict[str, bytes]:
            assert (request["MessageType"], request["SigningAlgorithm"]) == ("DIGEST", "ECDSA_SHA_256")
            algorithm = ec.ECDSA(Prehashed(hashes.SHA256()))
            return {"Signature": signer._key.sign(request["Message"], algorithm)}

    signature = KeyServiceSigner("alias/audit", KeyService()).sign(b"manifest")
    verify = verifier([signer.public_pem()])
    assert verify(signature, b"manifest")
    assert not verify(signature, b"another manifest")


def test_only_p256_public_keys_are_accepted() -> None:
    other = ec.generate_private_key(ec.SECP384R1()).public_key()
    pem = other.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    with pytest.raises(ValueError, match="P-256"):
        verifier([pem])


def test_the_offline_command_reports_and_fails(store: FileStore, capsys: pytest.CaptureFixture[str]) -> None:
    _record(4)
    _ship(store)
    key = store.root.parent / "key.pem"
    key.write_bytes(RepeatableSigner().public_pem())
    call_command("kh_worm_verify", str(store.root), "--public-key", str(key), "--expect-head", _head())
    assert json.loads(capsys.readouterr().out)["intact"] is True
    shutil.rmtree(store.root / "audit")
    with pytest.raises(CommandError, match="did not verify"):
        call_command("kh_worm_verify", str(store.root), "--public-key", str(key))


def test_shipping_needs_a_bucket_and_a_key() -> None:
    with pytest.raises(CommandError, match="AUDIT_WORM_BUCKET"):
        call_command("kh_ship_audit_worm")


@pytest.mark.production_database
@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_two_runs_at_once_leave_one_valid_chain(store: FileStore) -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")
    _record(5)

    def ship(_: int) -> str:
        try:
            _ship(store)
        except AuditSealingError:
            return "gave way"
        return "shipped"

    assert "shipped" in _run_together(2, ship)
    _ship(store)
    report = _verify(store, head=_head())
    assert report.intact, report.problems
    assert report.events == 5

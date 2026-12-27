"""Object storage: ceilings, content types, encryption and clean failure, with the remote service stubbed."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import boto3
import pytest
from botocore.response import StreamingBody
from botocore.stub import ANY, Stubber

from apps.filestore.local import LocalObjectStorage
from apps.filestore.s3 import PART_BYTES, S3ObjectStorage
from apps.filestore.storage import (
    AREA_RULES,
    MIB,
    OPAQUE,
    Area,
    ObjectMissingError,
    ObjectTooLargeError,
    StorageError,
    new_key,
    read_chunks,
)

BUCKETS = {
    Area.QUARANTINE: "arrivals",
    Area.CLEAN: "checked",
    Area.EXPORTS: "reports",
    Area.E2EE: "sealed",
    Area.SAFEGUARDING_EVIDENCE: "evidence",
    Area.CALL_RECORDINGS: "recordings",
}
ENCRYPTION = {"ServerSideEncryption": "aws:kms", "SSEKMSKeyId": "key-1", "BucketKeyEnabled": True}


@pytest.fixture
def remote(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[S3ObjectStorage, Stubber]]:
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(name, "unused")
    client = boto3.client("s3", region_name="eu-west-1")
    with Stubber(client) as stubber:
        yield S3ObjectStorage(client, BUCKETS, dict.fromkeys(Area, "key-1")), stubber
        stubber.assert_no_pending_responses()


def test_a_small_object_is_sent_once_and_encrypted(remote: tuple[S3ObjectStorage, Stubber]) -> None:
    storage, stubber = remote
    key = new_key(Area.CLEAN)
    expected = {"Bucket": "checked", "Key": key, "Body": b"abcdef", "ContentType": "application/pdf", **ENCRYPTION}
    stubber.add_response("put_object", {}, expected)
    stored = storage.put(key, [b"abc", b"def"], "application/pdf")
    assert (stored.size, stored.sha256) == (6, hashlib.sha256(b"abcdef").hexdigest())


def _start(stubber: Stubber, key: str) -> dict[str, Any]:
    target = {"Bucket": "arrivals", "Key": key}
    stubber.add_response("create_multipart_upload", {"UploadId": "u"}, {**target, "ContentType": OPAQUE, **ENCRYPTION})
    return {**target, "UploadId": "u"}


def test_a_large_object_is_sent_in_parts(remote: tuple[S3ObjectStorage, Stubber]) -> None:
    storage, stubber = remote
    key = new_key(Area.QUARANTINE)
    session = _start(stubber, key)
    for number in (1, 2):
        stubber.add_response("upload_part", {"ETag": f"e{number}"}, {**session, "PartNumber": number, "Body": ANY})
    parts = [{"PartNumber": 1, "ETag": "e1"}, {"PartNumber": 2, "ETag": "e2"}]
    stubber.add_response("complete_multipart_upload", {}, {**session, "MultipartUpload": {"Parts": parts}})
    assert storage.put(key, [bytes(MIB)] * 9, OPAQUE).size == 9 * MIB


@pytest.mark.parametrize("reason", ["service", "reader", "ceiling"])
def test_a_failed_large_upload_leaves_nothing_behind(remote: tuple[S3ObjectStorage, Stubber], reason: str) -> None:
    storage, stubber = remote
    key = new_key(Area.QUARANTINE)
    session = _start(stubber, key)

    def chunks() -> Iterator[bytes]:
        yield bytes(PART_BYTES)
        if reason == "reader":
            raise ConnectionError("the client went away")
        if reason == "ceiling":
            yield bytes(AREA_RULES[Area.QUARANTINE].max_bytes)

    if reason == "service":
        stubber.add_client_error("upload_part", "InternalError", http_status_code=400)
    else:
        stubber.add_response("upload_part", {"ETag": "e1"}, {**session, "PartNumber": 1, "Body": ANY})
    stubber.add_response("abort_multipart_upload", {}, session)
    expected = {"service": StorageError, "reader": ConnectionError, "ceiling": ObjectTooLargeError}[reason]
    with pytest.raises(expected):
        storage.put(key, chunks(), OPAQUE)


def test_a_missing_object_is_told_apart_from_an_outage(remote: tuple[S3ObjectStorage, Stubber]) -> None:
    storage, stubber = remote
    stubber.add_client_error("get_object", "NoSuchKey", http_status_code=404)
    with pytest.raises(ObjectMissingError), storage.open(new_key(Area.CLEAN)):
        pass
    stubber.add_client_error("get_object", "AccessDenied", http_status_code=403)
    with pytest.raises(StorageError) as refused, storage.open(new_key(Area.CLEAN)):
        pass
    assert not isinstance(refused.value, ObjectMissingError)


def test_an_object_cut_short_while_read_is_a_storage_error(remote: tuple[S3ObjectStorage, Stubber]) -> None:
    storage, stubber = remote
    stubber.add_response("get_object", {"Body": StreamingBody(io.BytesIO(b"abc"), 10)})
    with pytest.raises(StorageError), storage.open(new_key(Area.CLEAN)) as stream:
        list(read_chunks(stream))


@pytest.mark.parametrize("area", list(Area))
def test_reading_and_deleting_stay_in_the_areas_own_bucket(remote: tuple[S3ObjectStorage, Stubber], area: Area) -> None:
    storage, stubber = remote
    key = new_key(area)
    target = {"Bucket": BUCKETS[area], "Key": key}
    stubber.add_response("get_object", {"Body": StreamingBody(io.BytesIO(b"abc"), 3)}, target)
    stubber.add_response("delete_object", {}, target)
    with storage.open(key) as stream:
        assert stream.read() == b"abc"
    storage.delete(key)


def test_each_area_takes_only_its_own_types_and_sizes(tmp_path: Path) -> None:
    storage = LocalObjectStorage(tmp_path)
    with pytest.raises(ValueError, match="not allowed"):
        storage.put(new_key(Area.QUARANTINE), [b"x"], "application/pdf")
    with pytest.raises(ValueError, match="not allowed"):
        storage.put(new_key(Area.CLEAN), [b"x"], "text/html")
    limit = AREA_RULES[Area.QUARANTINE].max_bytes
    with pytest.raises(ObjectTooLargeError):
        storage.put(new_key(Area.QUARANTINE), [bytes(limit), b"x"], OPAQUE)
    assert [path for path in tmp_path.rglob("*") if path.is_file()] == []


@pytest.mark.parametrize("key", ["../secret", "clean/../../etc", "clean/x", "public/" + "0" * 36, ""])
def test_a_key_that_is_not_ours_is_refused(tmp_path: Path, key: str) -> None:
    storage = LocalObjectStorage(tmp_path)
    with pytest.raises(ValueError, match="Not a storage key"):
        storage.delete(key)


def _versions(key: str, *, kept: bool) -> dict[str, Any]:
    others = {"Key": f"{key}0", "VersionId": "not-ours"}
    return {
        "IsTruncated": False,
        "Versions": [{"Key": key, "VersionId": "v1"}] if kept else [],
        "DeleteMarkers": [{"Key": key, "VersionId": "m2"}, {"Key": key, "VersionId": "m1"}, others],
    }


def test_every_removal_of_an_object_is_undone(remote: tuple[S3ObjectStorage, Stubber]) -> None:
    storage, stubber = remote
    key = new_key(Area.CLEAN)
    stubber.add_response("list_object_versions", _versions(key, kept=True), {"Bucket": "checked", "Prefix": key})
    for marker in ("m2", "m1"):
        stubber.add_response("delete_object", {}, {"Bucket": "checked", "Key": key, "VersionId": marker})
    assert storage.undelete(key) is True


def test_an_object_without_a_version_cannot_come_back(remote: tuple[S3ObjectStorage, Stubber]) -> None:
    storage, stubber = remote
    key = new_key(Area.CLEAN)
    stubber.add_response("list_object_versions", _versions(key, kept=False), {"Bucket": "checked", "Prefix": key})
    assert storage.undelete(key) is False
    stubber.add_client_error("list_object_versions", "SlowDown", http_status_code=503)
    with pytest.raises(StorageError):
        storage.undelete(key)


def test_a_local_file_that_was_never_removed_is_there(tmp_path: Path) -> None:
    storage, key = LocalObjectStorage(tmp_path), new_key(Area.CLEAN)
    storage.put(key, [b"abc"], "application/pdf")
    assert storage.undelete(key) is True
    storage.delete(key)
    assert storage.undelete(key) is False

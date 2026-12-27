"""Private storage with a bucket for each area. Every object is encrypted with the configured key and never
given a public address."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from typing import Any, BinaryIO, cast

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings

from apps.filestore.storage import (
    MIB,
    Area,
    MeteredChunks,
    ObjectMissingError,
    StorageError,
    StoredObject,
    area_of,
)

# The smallest part the service accepts is 5 MiB, except for the last one.
PART_BYTES = 8 * MIB
_MISSING = frozenset({"NoSuchKey", "404", "NotFound"})


def _storage_error(exc: Exception) -> StorageError:
    if isinstance(exc, ClientError) and exc.response.get("Error", {}).get("Code") in _MISSING:
        return ObjectMissingError("The object does not exist.")
    return StorageError("The object store did not complete the request.")


def _parts(chunks: Iterable[bytes]) -> Iterator[bytes]:
    buffer = bytearray()
    for chunk in chunks:
        buffer += chunk
        while len(buffer) >= PART_BYTES:
            yield bytes(buffer[:PART_BYTES])
            del buffer[:PART_BYTES]
    yield bytes(buffer)


class S3ObjectStorage:
    def __init__(self, client: Any, buckets: Mapping[Area, str], kms_key_ids: Mapping[Area, str]) -> None:
        self._client = client
        self._buckets = dict(buckets)
        self._kms_key_ids = dict(kms_key_ids)

    @classmethod
    def from_settings(cls) -> S3ObjectStorage:
        config = Config(connect_timeout=5, read_timeout=30, retries={"max_attempts": 3, "mode": "standard"})
        client = boto3.client("s3", region_name=settings.AWS_REGION, config=config)
        buckets = {
            Area.QUARANTINE: settings.QUARANTINE_BUCKET,
            Area.CLEAN: settings.CLEAN_BUCKET,
            Area.EXPORTS: settings.EXPORTS_BUCKET,
            Area.E2EE: settings.E2EE_BUCKET,
            Area.SAFEGUARDING_EVIDENCE: settings.SAFEGUARDING_EVIDENCE_BUCKET,
            Area.CALL_RECORDINGS: settings.CALL_RECORDINGS_BUCKET,
        }
        keys = dict.fromkeys(Area, settings.DOCUMENTS_KMS_KEY_ID)
        keys[Area.SAFEGUARDING_EVIDENCE] = settings.SAFEGUARDING_KMS_KEY_ID
        keys[Area.CALL_RECORDINGS] = settings.CALL_RECORDINGS_KMS_KEY_ID
        return cls(client, buckets, keys)

    def _encryption(self, key: str) -> dict[str, Any]:
        return {
            "ServerSideEncryption": "aws:kms",
            "SSEKMSKeyId": self._kms_key_ids[area_of(key)],
            "BucketKeyEnabled": True,
        }

    def _target(self, key: str) -> dict[str, str]:
        return {"Bucket": self._buckets[area_of(key)], "Key": key}

    def put(self, key: str, chunks: Iterable[bytes], content_type: str) -> StoredObject:
        metered = MeteredChunks(key, chunks, content_type)
        target = self._target(key)
        parts = _parts(metered)
        first = next(parts)
        try:
            if len(first) < PART_BYTES:
                self._client.put_object(**target, Body=first, ContentType=content_type, **self._encryption(key))
                return metered.result()
            upload = self._client.create_multipart_upload(**target, ContentType=content_type, **self._encryption(key))
        except (BotoCoreError, ClientError) as exc:
            raise _storage_error(exc) from exc
        session = {**target, "UploadId": upload["UploadId"]}
        try:
            self._send_parts(session, first, parts)
        except (BotoCoreError, ClientError) as exc:
            self._abort(session)
            raise _storage_error(exc) from exc
        except BaseException:
            self._abort(session)
            raise
        return metered.result()

    def _send_parts(self, session: dict[str, str], first: bytes, rest: Iterator[bytes]) -> None:
        sent = []
        for number, body in enumerate(self._with_first(first, rest), start=1):
            if body:
                reply = self._client.upload_part(**session, PartNumber=number, Body=body)
                sent.append({"PartNumber": number, "ETag": reply["ETag"]})
        self._client.complete_multipart_upload(**session, MultipartUpload={"Parts": sent})

    @staticmethod
    def _with_first(first: bytes, rest: Iterator[bytes]) -> Iterator[bytes]:
        yield first
        yield from rest

    def _abort(self, session: dict[str, str]) -> None:
        try:
            self._client.abort_multipart_upload(**session)
        except (BotoCoreError, ClientError):
            # The bucket's lifecycle rule removes uploads that were never completed.
            return

    @contextmanager
    def open(self, key: str) -> Iterator[BinaryIO]:
        target = self._target(key)
        try:
            body = self._client.get_object(**target)["Body"]
        except (BotoCoreError, ClientError) as exc:
            raise _storage_error(exc) from exc
        try:
            yield cast(BinaryIO, body)
        except BotoCoreError as exc:
            raise _storage_error(exc) from exc
        finally:
            body.close()

    def delete(self, key: str) -> None:
        target = self._target(key)
        try:
            self._client.delete_object(**target)
        except (BotoCoreError, ClientError) as exc:
            raise _storage_error(exc) from exc

    def undelete(self, key: str) -> bool:
        """The buckets keep versions, so a removal only adds a marker on top. Without its markers the object is
        back. An interrupted sweep may have added several."""
        target = self._target(key)
        try:
            pages = self._client.get_paginator("list_object_versions").paginate(Bucket=target["Bucket"], Prefix=key)
            markers, is_kept = [], False
            for page in pages:
                markers += [item["VersionId"] for item in page.get("DeleteMarkers", []) if item["Key"] == key]
                is_kept = is_kept or any(item["Key"] == key for item in page.get("Versions", []))
            if is_kept:
                for marker in markers:
                    self._client.delete_object(**target, VersionId=marker)
        except (BotoCoreError, ClientError) as exc:
            raise _storage_error(exc) from exc
        return is_kept

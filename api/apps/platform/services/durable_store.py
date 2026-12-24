"""Write-once storage outside the main database, for records that must outlive it.

Objects are never replaced: writing the same bytes again succeeds, writing different bytes under an
existing key raises StoredObjectDiffersError.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from botocore.exceptions import ClientError
from django.conf import settings

from apps.platform.services.aws import aws_client

_KEY = re.compile(r"[a-z0-9][a-z0-9._-]*(?:/[a-z0-9][a-z0-9._-]*)*")
_ALREADY_EXISTS = frozenset({"PreconditionFailed", "ConditionalRequestConflict", "412", "409"})


class StoredObjectDiffersError(Exception):
    def __init__(self, key: str) -> None:
        super().__init__(f"{key} already holds different content.")
        self.key = key


class DurableStore(Protocol):
    def put_once(self, key: str, body: bytes, *, retain_until: datetime | None = None) -> None: ...

    def read(self, key: str) -> bytes: ...

    def keys(self, prefix: str) -> Iterator[str]: ...


def _checked(key: str) -> str:
    if not _KEY.fullmatch(key):
        raise ValueError(f"Invalid object key {key!r}.")
    return key


class FileStore:
    """A directory. For development, tests and restore drills; it cannot enforce retention."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def put_once(self, key: str, body: bytes, *, retain_until: datetime | None = None) -> None:
        path = self.root / _checked(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("xb") as file:
                file.write(body)
        except FileExistsError:
            if path.read_bytes() != body:
                raise StoredObjectDiffersError(key) from None

    def read(self, key: str) -> bytes:
        return (self.root / _checked(key)).read_bytes()

    def keys(self, prefix: str) -> Iterator[str]:
        found = (path.relative_to(self.root).as_posix() for path in self.root.rglob("*") if path.is_file())
        return iter(sorted(key for key in found if key.startswith(prefix)))


class ObjectStore:
    """A bucket in the isolated account. ``locked`` sets Compliance retention on each object."""

    def __init__(self, bucket: str, *, locked: bool = False, client: Any | None = None) -> None:
        self.bucket = bucket
        self.locked = locked
        self.client = client if client is not None else aws_client("s3")

    def put_once(self, key: str, body: bytes, *, retain_until: datetime | None = None) -> None:
        if self.locked and retain_until is None:
            raise ValueError("A locked store needs a retention date.")
        extra: dict[str, Any] = {}
        if self.locked:
            extra = {"ObjectLockMode": "COMPLIANCE", "ObjectLockRetainUntilDate": retain_until}
        try:
            self.client.put_object(
                Bucket=self.bucket,
                Key=_checked(key),
                Body=body,
                IfNoneMatch="*",
                ChecksumAlgorithm="SHA256",
                **extra,
            )
        except ClientError as exc:
            if str(exc.response.get("Error", {}).get("Code", "")) not in _ALREADY_EXISTS:
                raise
            if self.read(key) != body:
                raise StoredObjectDiffersError(key) from None

    def read(self, key: str) -> bytes:
        response = self.client.get_object(Bucket=self.bucket, Key=_checked(key))
        body: bytes = response["Body"].read()
        return body

    def keys(self, prefix: str) -> Iterator[str]:
        for page in self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
            for item in page.get("Contents", []):
                yield item["Key"]


def restore_control_store() -> DurableStore | None:
    """Where restore controls are kept apart from the database, or None when nothing is configured."""
    if bucket := getattr(settings, "RESTORE_CONTROL_BUCKET", ""):
        return ObjectStore(bucket)
    if directory := getattr(settings, "RESTORE_CONTROL_DIRECTORY", ""):
        return FileStore(Path(directory))
    return None

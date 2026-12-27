"""Private object storage behind one small interface.

Every area has its own content types and size ceiling. The web process writes only to quarantine and to the area for
encrypted chat files, which it cannot read inside; the worker does the rest. Keys are random, so they reveal nothing.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from collections.abc import Iterable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from typing import BinaryIO, Protocol

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

CHUNK_BYTES = 64 * 1024
MIB = 1024 * 1024
OPAQUE = "application/octet-stream"
_KEY = re.compile(r"(?:quarantine|clean|exports|e2ee|safeguarding_evidence|call_recordings)/[0-9a-f-]{36}")


class StorageError(Exception):
    """The store could not do what was asked; the same request may work later."""


class ObjectMissingError(StorageError):
    pass


class ObjectTooLargeError(Exception):
    pass


class Area(StrEnum):
    QUARANTINE = "quarantine"
    CLEAN = "clean"
    EXPORTS = "exports"
    E2EE = "e2ee"
    SAFEGUARDING_EVIDENCE = "safeguarding_evidence"
    CALL_RECORDINGS = "call_recordings"


@dataclass(frozen=True, slots=True)
class AreaRule:
    content_types: frozenset[str]
    max_bytes: int


AREA_RULES = {
    # Nothing in quarantine has been checked, so it is never labelled as anything a browser would open.
    Area.QUARANTINE: AreaRule(frozenset({OPAQUE}), 20 * MIB),
    Area.CLEAN: AreaRule(frozenset({"application/pdf", "image/jpeg", "image/png", "image/webp"}), 60 * MIB),
    Area.EXPORTS: AreaRule(frozenset({"text/csv", "application/json", "application/pdf"}), 100 * MIB),
    # Only the people in a chat can open these, so nothing about them can be checked here.
    Area.E2EE: AreaRule(frozenset({OPAQUE}), 16 * MIB + 16),
    Area.SAFEGUARDING_EVIDENCE: AreaRule(frozenset({OPAQUE, "application/zip"}), 400 * MIB),
    Area.CALL_RECORDINGS: AreaRule(frozenset({"video/mp4"}), 8 * 1024 * MIB),
}


@dataclass(frozen=True, slots=True)
class StoredObject:
    key: str
    size: int
    sha256: str


class ObjectStorage(Protocol):
    def put(self, key: str, chunks: Iterable[bytes], content_type: str) -> StoredObject: ...

    def open(self, key: str) -> AbstractContextManager[BinaryIO]: ...

    def delete(self, key: str) -> None:
        """Remove the object; one that is already gone is not an error."""
        ...

    def undelete(self, key: str) -> bool:
        """Undo every removal of the object; whether it can be read again."""
        ...


def new_key(area: Area) -> str:
    return f"{area.value}/{uuid.uuid4()}"


def area_of(key: str) -> Area:
    if not _KEY.fullmatch(key):
        raise ValueError("Not a storage key.")
    return Area(key.partition("/")[0])


class MeteredChunks:
    """Counts and hashes chunks as they pass, and stops at the area's ceiling before storing the excess."""

    def __init__(self, key: str, chunks: Iterable[bytes], content_type: str) -> None:
        self._key = key
        self._chunks = chunks
        self._rule = AREA_RULES[area_of(key)]
        self._digest = hashlib.sha256()
        self._size = 0
        if content_type not in self._rule.content_types:
            raise ValueError(f"{content_type!r} is not allowed in this storage area.")

    def __iter__(self) -> Iterator[bytes]:
        for chunk in self._chunks:
            self._size += len(chunk)
            if self._size > self._rule.max_bytes:
                raise ObjectTooLargeError
            self._digest.update(chunk)
            yield chunk

    def result(self) -> StoredObject:
        return StoredObject(self._key, self._size, self._digest.hexdigest())


def read_chunks(stream: BinaryIO, size: int = CHUNK_BYTES) -> Iterator[bytes]:
    while chunk := stream.read(size):
        yield chunk


@lru_cache(maxsize=1)
def _build(backend: str) -> ObjectStorage:
    if backend == "local":
        from apps.filestore.local import LocalObjectStorage

        return LocalObjectStorage(settings.FILE_STORAGE_LOCAL_ROOT)
    if backend == "s3":
        from apps.filestore.s3 import S3ObjectStorage

        return S3ObjectStorage.from_settings()
    raise ImproperlyConfigured("FILE_STORAGE_BACKEND must be 'local' or 's3'.")


def object_storage() -> ObjectStorage:
    return _build(settings.FILE_STORAGE_BACKEND)


def reset_object_storage() -> None:
    """Forget the cached store after a settings change."""
    _build.cache_clear()

"""Streams a stored file to its reader as an attachment no browser will render or keep."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import AbstractContextManager
from types import TracebackType
from typing import BinaryIO

from django.http import StreamingHttpResponse
from django.utils.http import content_disposition_header

from apps.filestore.storage import Area, ObjectStorage, StorageError, area_of, read_chunks
from apps.platform.domain.errors import DomainError


class FileStoreUnavailableError(DomainError):
    status_code = 503
    code = "service_unavailable"
    default_message = "Files are briefly unavailable. Try again shortly."


# An area is named here once somebody has decided that its files may leave as they are.
_SENT_FROM = (Area.CLEAN, Area.EXPORTS, Area.E2EE, Area.SAFEGUARDING_EVIDENCE)
FILE_POLICY = "sandbox; default-src 'none'"


class _OpenedObject:
    """Opens the object straight away, so a missing file is an error response and not a broken download,
    and closes it when the server closes the response."""

    def __init__(self, source: AbstractContextManager[BinaryIO]) -> None:
        self._source = source
        self._chunks = read_chunks(source.__enter__())

    def __iter__(self) -> Iterator[bytes]:
        return self._chunks

    def close(self, *exc: type[BaseException] | BaseException | TracebackType | None) -> None:
        self._source.__exit__(None, None, None)


def attachment(
    storage: ObjectStorage, key: str, *, file_name: str, content_type: str, size: int
) -> StreamingHttpResponse:
    if area_of(key) not in _SENT_FROM:
        raise ValueError("An unchecked file is never sent to anyone.")
    try:
        opened = _OpenedObject(storage.open(key))
    except StorageError as exc:
        raise FileStoreUnavailableError from exc
    response = StreamingHttpResponse(opened, content_type=content_type)
    response["Content-Length"] = str(size)
    response["Content-Disposition"] = content_disposition_header(as_attachment=True, filename=file_name) or "attachment"
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    response["Content-Security-Policy"] = FILE_POLICY
    return response

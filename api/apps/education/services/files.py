"""The stored file behind a transcript. The app that keeps documents supplies the implementation."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class StoredFile:
    name: str
    size: int
    content_type: str


class TranscriptFiles(Protocol):
    def find(self, owner_id: uuid.UUID, document_id: uuid.UUID) -> StoredFile | None:
        """The clean, finished file ``owner_id`` uploaded, or None when there is no such file.

        Answer only with a file that belongs to the owner's own record, since an erasure finds files by record.
        """
        ...


class NoFiles:
    """Used until document storage is connected: no document can be attached."""

    def find(self, owner_id: uuid.UUID, document_id: uuid.UUID) -> StoredFile | None:
        return None


_files: TranscriptFiles = NoFiles()


def transcript_files() -> TranscriptFiles:
    return _files


def set_transcript_files(files: TranscriptFiles | None) -> TranscriptFiles:
    """Install ``files`` (None restores the default) and return the one it replaced."""
    global _files
    previous = _files
    _files = files or NoFiles()
    return previous

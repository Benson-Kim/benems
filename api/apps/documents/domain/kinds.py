"""Which files are accepted, decided from their bytes. The client's file name and content type are never trusted."""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from enum import StrEnum
from typing import BinaryIO

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
# Rebuilding an image can make it larger than the original.
MAX_CLEAN_BYTES = 60 * 1024 * 1024
MAX_IMAGE_PIXELS = 25_000_000
SNIFF_BYTES = 16


class FileKind(StrEnum):
    PDF = "pdf"
    JPEG = "jpeg"
    PNG = "png"
    WEBP = "webp"


class Refusal(StrEnum):
    """Why a file was refused, as a stable code the client can explain."""

    UNSUPPORTED_TYPE = "unsupported_type"
    MIXED_CONTENT = "mixed_content"
    MALWARE = "malware_found"
    DAMAGED = "damaged_file"
    TOO_MANY_PIXELS = "too_many_pixels"
    ANIMATED = "animated_image"
    PASSWORD_PROTECTED = "password_protected"  # noqa: S105 (a refusal code)
    TOO_COMPLEX = "too_complex"
    UNSAFE_STRUCTURE = "unsafe_structure"
    TOO_LARGE = "too_large_after_cleaning"


class FileRefusedError(Exception):
    def __init__(self, refusal: Refusal) -> None:
        self.refusal = refusal
        super().__init__(refusal.value)


@dataclass(frozen=True, slots=True)
class KindRule:
    mime: str
    extension: str


KIND_RULES = {
    FileKind.PDF: KindRule("application/pdf", ".pdf"),
    FileKind.JPEG: KindRule("image/jpeg", ".jpg"),
    FileKind.PNG: KindRule("image/png", ".png"),
    FileKind.WEBP: KindRule("image/webp", ".webp"),
}

_MARKUP = re.compile(rb"<\s*(?:!doctype\s+html|html|head|body|script|svg|iframe|\?php)|<\?php", re.IGNORECASE)
# Readers accept a PDF header anywhere in the first kilobyte.
_PDF_HEADER_WINDOW = 1024
_EDGE_WINDOW = 4096


def sniff(head: bytes) -> FileKind | None:
    """The accepted kind these leading bytes belong to, or None."""
    if head.startswith(b"%PDF-"):
        return FileKind.PDF
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return FileKind.PNG
    if head.startswith(b"\xff\xd8\xff"):
        return FileKind.JPEG
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return FileKind.WEBP
    return None


def _window(stream: BinaryIO, start: int, length: int) -> bytes:
    stream.seek(start)
    return stream.read(length)


def identify(stream: BinaryIO) -> FileKind:
    """The kind of a complete file, refusing one that is also valid as something else."""
    stream.seek(0, 2)
    size = stream.tell()
    head = _window(stream, 0, _EDGE_WINDOW)
    tail = _window(stream, max(0, size - _EDGE_WINDOW), _EDGE_WINDOW)
    kind = sniff(head[:SNIFF_BYTES])
    if kind is None:
        raise FileRefusedError(Refusal.UNSUPPORTED_TYPE)
    # A ZIP directory is read from the end of a file, so archives, JARs and Office files hide behind any header.
    stream.seek(0)
    if zipfile.is_zipfile(stream):
        raise FileRefusedError(Refusal.MIXED_CONTENT)
    if kind is FileKind.PDF:
        # Anything may be appended after the last end marker, however long, so all of it is read.
        stream.seek(0)
        _, marker, after = stream.read().rpartition(b"%%EOF")
        edges = head[:_PDF_HEADER_WINDOW], after if marker else b""
    else:
        if b"%PDF-" in head[:_PDF_HEADER_WINDOW]:
            raise FileRefusedError(Refusal.MIXED_CONTENT)
        edges = head, tail
    if any(_MARKUP.search(edge) for edge in edges):
        raise FileRefusedError(Refusal.MIXED_CONTENT)
    stream.seek(0)
    return kind

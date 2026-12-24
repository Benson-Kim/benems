"""Removes what a camera or editor wrote about a picture, such as where it was taken, without re-encoding it.

A picture inside a PDF is stored as the original JPEG or JPEG 2000 bytes, with everything they carry.
"""

from __future__ import annotations

import re

from apps.documents.domain.kinds import FileRefusedError, Refusal

_START = b"\xff\xd8"
_END = 0xD9
_SCAN = 0xDA
# Markers without a length: restart points and one private marker.
_BARE = frozenset({0x01, *range(0xD0, 0xD8)})
# Everything an application may add, and comments. The JFIF header (E0) and Adobe's colour marker (EE) stay,
# because they change how the picture is drawn.
_DROPPED = frozenset({*range(0xE1, 0xEE), 0xEF, 0xFE})
_NEXT_MARKER = re.compile(rb"\xff[^\x00\xff\xd0-\xd7]", re.DOTALL)

_JP2_SIGNATURE = b"\x00\x00\x00\x0cjP  \r\n\x87\n"
_JP2_DROPPED = frozenset({b"uuid", b"xml ", b"uinf"})


def without_jpeg_details(data: bytes) -> bytes:
    """Also drops whatever follows the end of the picture, where phones put a second one with its own details."""
    position = data.find(_START)
    if position < 0:
        raise FileRefusedError(Refusal.DAMAGED)
    kept = [_START]
    position += len(_START)
    while (found := _NEXT_MARKER.search(data, position)) is not None:
        start, marker = found.start(), data[found.start() + 1]
        if marker == _END:
            break
        if marker in _BARE:
            position = start + 2
            continue
        length = int.from_bytes(data[start + 2 : start + 4], "big")
        end = start + 2 + length
        if length < 2 or end > len(data):
            raise FileRefusedError(Refusal.DAMAGED)
        if marker == _SCAN:
            after = _NEXT_MARKER.search(data, end)
            end = after.start() if after else len(data)
        if marker not in _DROPPED:
            kept.append(data[start:end])
        position = end
    return b"".join([*kept, bytes((0xFF, _END))])


def without_jpeg2000_details(data: bytes) -> bytes:
    if not data.startswith(_JP2_SIGNATURE):
        return data
    kept, position = [], 0
    while position + 8 <= len(data):
        size, kind = int.from_bytes(data[position : position + 4], "big"), data[position + 4 : position + 8]
        if size == 1:
            size = int.from_bytes(data[position + 8 : position + 16], "big")
        elif size == 0:
            size = len(data) - position
        if size < 8 or position + size > len(data):
            raise FileRefusedError(Refusal.DAMAGED)
        if kind not in _JP2_DROPPED:
            kept.append(data[position : position + size])
        position += size
    return b"".join(kept)

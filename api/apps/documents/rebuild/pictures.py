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
# Everything an application may add, and comments. The JFIF header and Adobe's colour marker (EE) stay, because
# they change how the picture is drawn.
_DROPPED = frozenset({*range(0xE1, 0xEE), 0xEF, 0xFE})
_JFIF_SEGMENT = 0xE0
_NEXT_MARKER = re.compile(rb"\xff[^\x00\xff\xd0-\xd7]", re.DOTALL)

_JP2_SIGNATURE = b"\x00\x00\x00\x0cjP  \r\n\x87\n"
_JP2_DROPPED = frozenset({b"uuid", b"xml ", b"uinf"})
# Boxes that hold other boxes, and the one that holds the picture itself.
_JP2_CONTAINERS = frozenset({b"jp2h", b"res ", b"asoc", b"jpch", b"jplh", b"cgrp", b"ftbl"})
_JP2_PICTURE = b"jp2c"
_MAX_BOX_DEPTH = 8

_J2K_START = b"\xff\x4f\xff\x51"
_J2K_COMMENT = 0x64
# The lengths of the picture's parts, only there to find them faster, and wrong once a comment inside is gone.
_J2K_PART_LENGTHS = 0x55
_J2K_PART = 0x90
_J2K_DATA = 0x93
_J2K_END = 0xD9
_J2K_PART_HEADER = 12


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
        # Other headers under the same marker carry a small second picture.
        is_extension = marker == _JFIF_SEGMENT and data[start + 4 : start + 9] != b"JFIF\0"
        if marker not in _DROPPED and not is_extension:
            kept.append(data[start:end])
        position = end
    return b"".join([*kept, bytes((0xFF, _END))])


def _segments(data: bytes, position: int, last: int) -> tuple[list[tuple[int, bytes]], int]:
    """The marker segments from ``position`` up to the marker ``last`` or one that starts or ends a part."""
    found: list[tuple[int, bytes]] = []
    while True:
        if position + 2 > len(data) or data[position] != 0xFF:
            raise FileRefusedError(Refusal.DAMAGED)
        marker = data[position + 1]
        if marker in (last, _J2K_PART, _J2K_END):
            return found, position
        length = int.from_bytes(data[position + 2 : position + 4], "big")
        end = position + 2 + length
        if length < 2 or end > len(data):
            raise FileRefusedError(Refusal.DAMAGED)
        found.append((marker, data[position:end]))
        position = end


def _without_codestream_comments(data: bytes) -> bytes:
    head, position = _segments(data, 2, _J2K_PART)
    parts = []
    while data[position : position + 2] == bytes((0xFF, _J2K_PART)):
        start = position
        length = int.from_bytes(data[start + 6 : start + 10], "big")
        end = start + length if length else len(data)
        inner, body = _segments(data, start + _J2K_PART_HEADER, _J2K_DATA)
        if data[body + 1] != _J2K_DATA or not body < end <= len(data):
            raise FileRefusedError(Refusal.DAMAGED)
        kept = b"".join(segment for marker, segment in inner if marker != _J2K_COMMENT)
        size = _J2K_PART_HEADER + len(kept) + end - body if length else 0
        parts += [data[start : start + 6], size.to_bytes(4, "big"), data[start + 10 : start + _J2K_PART_HEADER]]
        parts += [kept, data[body:end]]
        position = end
    if position < len(data) and data[position : position + 2] != bytes((0xFF, _J2K_END)):
        raise FileRefusedError(Refusal.DAMAGED)
    dropped = (_J2K_COMMENT, _J2K_PART_LENGTHS)
    kept_head = [segment for marker, segment in head if marker not in dropped]
    return b"".join([data[:2], *kept_head, *parts, data[position : position + 2]])


def _without_box_details(data: bytes, depth: int = 0) -> bytes:
    if depth > _MAX_BOX_DEPTH:
        raise FileRefusedError(Refusal.TOO_COMPLEX)
    kept, position = [], 0
    while position + 8 <= len(data):
        size, kind = int.from_bytes(data[position : position + 4], "big"), data[position + 4 : position + 8]
        header = 8
        if size == 1:
            size, header = int.from_bytes(data[position + 8 : position + 16], "big"), 16
        elif size == 0:
            size = len(data) - position
        if size < header or position + size > len(data):
            raise FileRefusedError(Refusal.DAMAGED)
        content = data[position + header : position + size]
        if kind in _JP2_CONTAINERS:
            content = _without_box_details(content, depth + 1)
        elif kind == _JP2_PICTURE and content.startswith(_J2K_START):
            content = _without_codestream_comments(content)
        if kind not in _JP2_DROPPED:
            kept.append((len(content) + 8).to_bytes(4, "big") + kind + content)
        position += size
    return b"".join(kept)


def without_jpeg2000_details(data: bytes) -> bytes:
    if data.startswith(_J2K_START):
        return _without_codestream_comments(data)
    if not data.startswith(_JP2_SIGNATURE):
        raise FileRefusedError(Refusal.DAMAGED)
    return _without_box_details(data)

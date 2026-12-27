"""Commitments that let a recipient prove later what a message said, without the server reading any other message.

The sender commits to the exact text under a one-time key that only recipients learn. The server adds its own tag over
that commitment and what it saw itself: who sent it, from which device, where and when. A report reveals the text and
the key, and both values are then worked out again.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

COMMIT_LABEL = b"benems-frank-commit-v1"
SERVER_LABEL = b"benems-frank-srv-v1"
KEY_BYTES = 32
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def canonical_json(value: Mapping[str, Any]) -> bytes:
    """RFC 8785 for what a payload may hold: plain names, text, whole numbers and lists of such objects."""
    _refuse_other_values(value)
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")


def _refuse_other_values(value: object) -> None:
    if isinstance(value, Mapping):
        for name, item in value.items():
            if not isinstance(name, str) or not name.isascii():
                raise ValueError("Names are plain text.")
            _refuse_other_values(item)
    elif isinstance(value, Sequence) and not isinstance(value, str | bytes):
        for item in value:
            _refuse_other_values(item)
    elif isinstance(value, bool) or not isinstance(value, str | int):
        raise ValueError("Only text and whole numbers have one written form here.")
    elif isinstance(value, int) and not 0 <= value < 2**53:
        raise ValueError("The number is out of range.")


@dataclass(frozen=True, slots=True)
class RevealedAttachment:
    attachment_id: uuid.UUID
    plaintext_sha256: str
    ciphertext_sha256: str
    file_key_b64: str
    file_iv_b64: str


@dataclass(frozen=True, slots=True)
class RevealedPayload:
    room_id: uuid.UUID
    epoch: int
    sender_user_id: uuid.UUID
    sender_device_id: uuid.UUID
    text: str
    attachments: tuple[RevealedAttachment, ...]

    def canonical(self) -> bytes:
        return canonical_json(
            {
                "room_id": str(self.room_id),
                "epoch": self.epoch,
                "sender_user_id": str(self.sender_user_id),
                "sender_device_id": str(self.sender_device_id),
                "text": self.text,
                "attachments": [
                    {
                        "attachment_id": str(item.attachment_id),
                        "plaintext_sha256": item.plaintext_sha256,
                        "ciphertext_sha256": item.ciphertext_sha256,
                        "file_key_b64": item.file_key_b64,
                        "file_iv_b64": item.file_iv_b64,
                    }
                    for item in self.attachments
                ],
            }
        )


def commitment(franking_key: bytes, payload: RevealedPayload) -> bytes:
    if len(franking_key) != KEY_BYTES:
        raise ValueError("A franking key has 32 bytes.")
    return hmac.new(franking_key, COMMIT_LABEL + payload.canonical(), hashlib.sha256).digest()


def microseconds(moment: datetime) -> int:
    return (moment - _EPOCH) // timedelta(microseconds=1)


def attachments_digest(attachment_ids: Collection[uuid.UUID]) -> bytes:
    return hashlib.sha256(b"".join(sorted(item.bytes for item in attachment_ids))).digest()


@dataclass(frozen=True, slots=True)
class Stamp:
    """What the server saw when it took a message in."""

    key_id: int
    room_id: uuid.UUID
    epoch: int
    message_id: uuid.UUID
    sender_user_id: uuid.UUID
    sender_device_id: uuid.UUID
    created_at: datetime
    attachment_ids: tuple[uuid.UUID, ...]
    commitment: bytes

    def tag(self, server_key: bytes) -> bytes:
        if len(self.commitment) != KEY_BYTES or len(server_key) != KEY_BYTES:
            raise ValueError("Keys and commitments have 32 bytes.")
        # Every part has a fixed length, so no two different stamps give the same bytes.
        text = b"".join(
            (
                SERVER_LABEL,
                self.key_id.to_bytes(2, "big"),
                self.room_id.bytes,
                self.epoch.to_bytes(8, "big"),
                self.message_id.bytes,
                self.sender_user_id.bytes,
                self.sender_device_id.bytes,
                microseconds(self.created_at).to_bytes(8, "big", signed=True),
                attachments_digest(self.attachment_ids),
                self.commitment,
            )
        )
        return hmac.new(server_key, text, hashlib.sha256).digest()


def same(first: bytes, second: bytes) -> bool:
    return hmac.compare_digest(first, second)

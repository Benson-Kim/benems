"""One public log of which device key belongs to whom. Each entry names the one before it, so a server that shows two
people different keys must keep two logs, and their heads then differ."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import datetime

from apps.messaging.domain.chat_rules import KeyEvent
from apps.messaging.domain.franking import microseconds

LABEL = b"benems-chat-key-log-v1"
FIRST_PREVIOUS = bytes(32)


@dataclass(frozen=True, slots=True)
class LogHead:
    sequence: int
    entry_hash: bytes

    def encode(self) -> bytes:
        return self.sequence.to_bytes(8, "big") + self.entry_hash

    @classmethod
    def decode(cls, data: bytes) -> LogHead:
        if len(data) != 40:
            raise ValueError("A log head has 40 bytes.")
        return cls(int.from_bytes(data[:8], "big"), data[8:])


def entry_hash(
    *,
    sequence: int,
    previous: bytes,
    event: KeyEvent,
    user_id: uuid.UUID,
    device_id: uuid.UUID,
    public_key: bytes,
    created_at: datetime,
) -> bytes:
    name = event.value.encode("ascii")
    return hashlib.sha256(
        b"".join(
            (
                LABEL,
                sequence.to_bytes(8, "big"),
                previous,
                len(name).to_bytes(1, "big"),
                name,
                user_id.bytes,
                device_id.bytes,
                public_key,
                microseconds(created_at).to_bytes(8, "big", signed=True),
            )
        )
    ).digest()

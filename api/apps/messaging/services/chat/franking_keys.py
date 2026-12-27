"""The server's own keys for proving what it saw, numbered so that old proofs still check after a new key."""

from __future__ import annotations

from django.conf import settings


def current_key() -> tuple[int, bytes]:
    keys: dict[int, bytes] = settings.CHAT_FRANKING_KEYS
    number = max(keys)
    return number, keys[number]


def key_numbered(number: int) -> bytes | None:
    keys: dict[int, bytes] = settings.CHAT_FRANKING_KEYS
    return keys.get(number)

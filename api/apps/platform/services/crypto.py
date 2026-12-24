"""Symmetric encryption for secrets stored in the database.

Each key ring is a setting listing keys, newest first: the first encrypts and every one decrypts, so keys
rotate without a flag day. A value no key can decrypt raises cryptography's InvalidToken rather than being
returned.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum
from functools import lru_cache

from cryptography.fernet import Fernet, MultiFernet
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


class KeyRing(StrEnum):
    """Separate rings, so the mail worker that opens invitation tokens never holds a key to MFA secrets."""

    MFA = "MFA_ENCRYPTION_KEYS"
    OUTBOX = "OUTBOX_ENCRYPTION_KEYS"


@lru_cache(maxsize=8)
def _multi_fernet(keys: tuple[str, ...]) -> MultiFernet:
    return MultiFernet([Fernet(key.encode("ascii")) for key in keys])


def _cipher(ring: KeyRing) -> MultiFernet:
    keys = tuple(getattr(settings, ring.value, ()) or ())
    if not keys:
        raise ImproperlyConfigured(f"{ring.value} must list at least one Fernet key.")
    return _multi_fernet(keys)


def seal(plaintext: str, ring: KeyRing) -> str:
    return _cipher(ring).encrypt(plaintext.encode("utf-8")).decode("ascii")


def unseal(ciphertext: str, ring: KeyRing) -> str:
    return _cipher(ring).decrypt(ciphertext.encode("ascii")).decode("utf-8")


def reseal(ciphertext: str, ring: KeyRing) -> str:
    """Re-encrypt under the newest key, for rotating stored values."""
    return _cipher(ring).rotate(ciphertext.encode("ascii")).decode("ascii")


# Each re-encrypts one app's sealed values under the newest key and returns how many. An app that stores
# sealed values without registering would lose them when the oldest key is retired.
RESEALERS: dict[str, Callable[[], int]] = {}

"""Symmetric encryption for secrets stored in the database, keyed by settings.MFA_ENCRYPTION_KEYS.

The first key encrypts; every listed key decrypts, so keys rotate without a flag day. A value no key
can decrypt raises cryptography's InvalidToken rather than being returned.
"""

from __future__ import annotations

from functools import lru_cache

from cryptography.fernet import Fernet, MultiFernet
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


@lru_cache(maxsize=4)
def _multi_fernet(keys: tuple[str, ...]) -> MultiFernet:
    return MultiFernet([Fernet(key.encode("ascii")) for key in keys])


def _cipher() -> MultiFernet:
    keys = tuple(getattr(settings, "MFA_ENCRYPTION_KEYS", ()) or ())
    if not keys:
        raise ImproperlyConfigured("MFA_ENCRYPTION_KEYS must list at least one Fernet key.")
    return _multi_fernet(keys)


def seal(plaintext: str) -> str:
    return _cipher().encrypt(plaintext.encode("utf-8")).decode("ascii")


def unseal(ciphertext: str) -> str:
    return _cipher().decrypt(ciphertext.encode("ascii")).decode("utf-8")


def reseal(ciphertext: str) -> str:
    """Re-encrypt under the newest key, for rotating stored values."""
    return _cipher().rotate(ciphertext.encode("ascii")).decode("ascii")

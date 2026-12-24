"""Text in append-only tables, encrypted under a key that belongs to one beneficiary.

Such a row can never change, so destroying the key is the only way to erase what it says about a person.
The app that keeps the keys supplies the implementation.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any, Protocol

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

SUBJECT_KIND = "beneficiary"
ERASED = "[erased]"


class SubjectTextSealer(Protocol):
    def seal(self, subject_kind: str, subject_id: uuid.UUID, plaintext: str) -> str: ...

    def unseal(self, subject_kind: str, subject_id: uuid.UUID, token: str) -> str | None:
        """None once the person's data has been erased."""
        ...


class NoKeys:
    """Used until the keys are connected. Only a development database may hold text that cannot be erased."""

    def seal(self, subject_kind: str, subject_id: uuid.UUID, plaintext: str) -> str:
        self._require_development()
        return plaintext

    def unseal(self, subject_kind: str, subject_id: uuid.UUID, token: str) -> str | None:
        self._require_development()
        return token

    @staticmethod
    def _require_development() -> None:
        if not settings.DEBUG:
            raise ImproperlyConfigured("Connect a sealer before recording or reading text that can never be changed.")


_sealer: SubjectTextSealer = NoKeys()


def set_text_sealer(sealer: SubjectTextSealer | None) -> SubjectTextSealer:
    """Install ``sealer`` (None restores the default) and return the one it replaced."""
    global _sealer
    previous = _sealer
    _sealer = sealer or NoKeys()
    return previous


def seal_text(beneficiary_id: uuid.UUID, text: str) -> str:
    text = text.strip()
    return _sealer.seal(SUBJECT_KIND, beneficiary_id, text) if text else ""


def reveal(rows: Iterable[Any], *fields: str, subject: str = "beneficiary_id") -> None:
    """Replace the sealed ``fields`` of rows about to be returned with what they say."""
    for row in rows:
        for field in fields:
            if token := getattr(row, field):
                text = _sealer.unseal(SUBJECT_KIND, getattr(row, subject), token)
                setattr(row, field, ERASED if text is None else text)

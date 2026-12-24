"""An in-memory stand-in for the keys that make append-only text erasable."""

from __future__ import annotations

import uuid
from base64 import urlsafe_b64decode, urlsafe_b64encode

from apps.platform.domain.errors import ConflictError


class InMemorySealer:
    def __init__(self) -> None:
        self._erased: set[tuple[str, uuid.UUID]] = set()

    def erase(self, subject_kind: str, subject_id: uuid.UUID) -> None:
        self._erased.add((subject_kind, subject_id))

    def seal(self, subject_kind: str, subject_id: uuid.UUID, plaintext: str) -> str:
        if (subject_kind, subject_id) in self._erased:
            raise ConflictError("This person's data has been erased.")
        return f"{subject_kind}:{subject_id}:{urlsafe_b64encode(plaintext.encode()).decode()}"

    def unseal(self, subject_kind: str, subject_id: uuid.UUID, token: str) -> str | None:
        kind, owner, sealed = token.split(":")
        # A real key opens only what it sealed, so asking for the wrong person must fail here too.
        assert (kind, owner) == (subject_kind, str(subject_id)), "Unsealed for someone else."
        return None if (subject_kind, subject_id) in self._erased else urlsafe_b64decode(sealed).decode()

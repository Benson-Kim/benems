"""Text in append-only tables, encrypted under a key that belongs to one beneficiary.

Such a row can never change, so destroying the key is the only way to erase what it says about a person.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

from apps.platform.services.personal_data import ERASED_TEXT
from apps.retention.services.subject_keys import SubjectTextSealer

SUBJECT_KIND = "beneficiary"
_sealer = SubjectTextSealer()


def seal_text(beneficiary_id: uuid.UUID, text: str) -> str:
    text = text.strip()
    return _sealer.seal(SUBJECT_KIND, beneficiary_id, text) if text else ""


def reveal(rows: Iterable[Any], *fields: str, subject: str = "beneficiary_id") -> None:
    """Replace the sealed ``fields`` of rows about to be returned with what they say."""
    sealed = [(row, field) for row in rows for field in fields if getattr(row, field)]
    texts = _sealer.unseal_each(SUBJECT_KIND, [(getattr(row, subject), getattr(row, field)) for row, field in sealed])
    for (row, field), text in zip(sealed, texts, strict=True):
        setattr(row, field, ERASED_TEXT if text is None else text)

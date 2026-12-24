"""An in-memory stand-in for the app that keeps uploaded documents."""

from __future__ import annotations

import uuid

from apps.education.services.files import StoredFile


class InMemoryFiles:
    def __init__(self) -> None:
        self._uploads: dict[tuple[uuid.UUID, uuid.UUID], StoredFile] = {}

    def upload(self, owner_id: uuid.UUID, name: str = "transcript.pdf") -> uuid.UUID:
        """A clean, finished upload of ``owner_id``'s, by the id it is attached with."""
        document_id = uuid.uuid4()
        self._uploads[owner_id, document_id] = StoredFile(name, 1000, "application/pdf")
        return document_id

    def find(self, owner_id: uuid.UUID, document_id: uuid.UUID) -> StoredFile | None:
        return self._uploads.get((owner_id, document_id))

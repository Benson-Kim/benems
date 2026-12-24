"""What an app must offer to receive imported rows of one kind."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Mapping
from datetime import datetime
from typing import Protocol

from apps.identity.models import AppUser
from apps.imports.domain.rows import ImportedRow

References = Mapping[str, uuid.UUID]


class ImportTarget(Protocol):
    """Every method runs inside the import's transaction, in a system context, after authorization.

    ``create`` and ``update`` must not record audit events of their own: the import records one event
    that covers every row, because each event holds a lock that all writers share.
    """

    kind: str
    schema: type[ImportedRow]
    # Columns that name a record of another kind by its key in the same source, such as a school.
    references: Mapping[str, str]

    def find_existing(self, row: ImportedRow) -> uuid.UUID | None:
        """A record that is certainly the same one, although no import has linked it yet."""
        ...

    def lock(self, target_ids: Collection[uuid.UUID]) -> None:
        """Lock the records in id order until the transaction ends."""
        ...

    def fingerprints(self, target_ids: Collection[uuid.UUID]) -> Mapping[uuid.UUID, str]:
        """A value per existing record that changes whenever the record does, such as its version."""
        ...

    def matches(self, target_id: uuid.UUID, row: ImportedRow, references: References) -> bool:
        """True when applying the row would change nothing."""
        ...

    def create(self, actor: AppUser, row: ImportedRow, references: References, now: datetime) -> uuid.UUID: ...

    def update(
        self, actor: AppUser, target_id: uuid.UUID, row: ImportedRow, references: References, now: datetime
    ) -> None: ...


_TARGETS: dict[str, ImportTarget] = {}


def register_import_target(target: ImportTarget) -> None:
    _TARGETS[target.kind] = target


def import_target(kind: str) -> ImportTarget | None:
    return _TARGETS.get(kind)

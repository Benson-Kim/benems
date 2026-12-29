"""Records of other modules that a committee may share. Each module says which of them a committee owns and what one
is called, so nothing here has to know about them."""

from __future__ import annotations

import uuid
from typing import Protocol

from apps.workspaces.domain.sharing import ResourceType
from apps.workspaces.services.locks import Caller


class SharedKind(Protocol):
    def owns(self, workspace_id: uuid.UUID, record_id: uuid.UUID) -> bool:
        """Called with system rights."""

    def title(self, caller: Caller, record_id: uuid.UUID) -> str | None:
        """None when the caller may not open the record."""


class SharedRecords:
    def __init__(self) -> None:
        self._kinds: dict[str, SharedKind] = {}

    def register(self, kind: ResourceType, records: SharedKind) -> None:
        self._kinds[kind.value] = records

    def owns(self, workspace_id: uuid.UUID, kind: ResourceType, record_id: uuid.UUID) -> bool:
        records = self._kinds.get(kind.value)
        return records is not None and records.owns(workspace_id, record_id)

    def title(self, caller: Caller, kind: str, record_id: uuid.UUID | None) -> str | None:
        records = self._kinds.get(kind)
        return records.title(caller, record_id) if records is not None and record_id is not None else None


shared_records = SharedRecords()

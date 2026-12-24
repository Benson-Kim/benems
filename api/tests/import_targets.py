"""Import targets that keep their records in memory, standing in for the apps that own them."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Collection, Mapping
from datetime import datetime
from typing import Any

from apps.identity.models import AppUser
from apps.imports.domain.rows import ImportedRow
from apps.imports.domain.targets import References


class MemoryTarget:
    def __init__(self, kind: str, schema: type[ImportedRow], references: Mapping[str, str], match_on: str) -> None:
        self.kind = kind
        self.schema = schema
        self.references = references
        self.match_on = match_on
        self.records: dict[uuid.UUID, dict[str, Any]] = {}
        self.fail_on = ""

    def _values(self, row: ImportedRow, references: References) -> dict[str, Any]:
        return {**row.model_dump(mode="json", exclude={"source_key"}), **{k: str(v) for k, v in references.items()}}

    def find_existing(self, row: ImportedRow) -> uuid.UUID | None:
        name = getattr(row, self.match_on)
        return next((key for key, record in self.records.items() if record[self.match_on] == name), None)

    def lock(self, target_ids: Collection[uuid.UUID]) -> None:
        return None

    def fingerprints(self, target_ids: Collection[uuid.UUID]) -> Mapping[uuid.UUID, str]:
        return {
            key: hashlib.sha256(json.dumps(self.records[key], sort_keys=True).encode()).hexdigest()
            for key in target_ids
            if key in self.records
        }

    def matches(self, target_id: uuid.UUID, row: ImportedRow, references: References) -> bool:
        return self.records[target_id] == self._values(row, references)

    def create(self, actor: AppUser, row: ImportedRow, references: References, now: datetime) -> uuid.UUID:
        if row.source_key == self.fail_on:
            raise RuntimeError("The record could not be written")
        target_id = uuid.uuid4()
        self.records[target_id] = self._values(row, references)
        return target_id

    def update(
        self, actor: AppUser, target_id: uuid.UUID, row: ImportedRow, references: References, now: datetime
    ) -> None:
        self.records[target_id] = self._values(row, references)

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from apps.identity.api.schemas import PagedResponse, PageQuery, Strict
from apps.imports.domain.rows import Cell
from apps.imports.services.batches import MAX_ROWS_PER_CALL

Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
ImportStatus = Literal["staged", "previewed", "committed", "discarded"]
RowAction = Literal["pending", "create", "update", "link", "unchanged", "invalid"]


class ImportCreate(Strict):
    kind: Code
    source: Code


class ImportRowsCreate(Strict):
    rows: list[dict[str, Cell]] = Field(min_length=1, max_length=MAX_ROWS_PER_CALL)


class ImportCommit(Strict):
    preview_digest: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class ImportRowQuery(PageQuery):
    action: RowAction | None = None


class ImportResponse(Strict):
    id: uuid.UUID
    kind: str
    source: str
    status: ImportStatus
    row_count: int
    preview_digest: str
    counts: dict[str, int]
    uploaded_by_id: uuid.UUID
    committed_by_id: uuid.UUID | None
    created_at: datetime
    previewed_at: datetime | None
    closed_at: datetime | None


class ImportListResponse(PagedResponse):
    items: list[ImportResponse]


class ImportRowError(Strict):
    field: str
    message: str


class ImportRowResponse(Strict):
    row_number: int
    source_key: str
    values: dict[str, Cell]
    cleaned_fields: list[str]
    errors: list[ImportRowError]
    action: RowAction
    target_id: uuid.UUID | None


class ImportRowListResponse(PagedResponse):
    items: list[ImportRowResponse]

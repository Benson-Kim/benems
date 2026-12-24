from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from apps.exports.domain.datasets import Sensitivity
from apps.exports.models import ExportFormat
from apps.exports.services.requests import MIN_PURPOSE_LENGTH
from apps.identity.api.schemas import Strict

Key = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]
Purpose = Annotated[str, StringConstraints(strip_whitespace=True, min_length=MIN_PURPOSE_LENGTH, max_length=1000)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
ExportStatus = Literal["awaiting_approval", "queued", "processing", "ready", "declined", "failed", "expired"]


class ColumnResponse(Strict):
    key: str
    label: str
    sensitivity: Sensitivity


class DatasetResponse(Strict):
    key: str
    label: str
    row_scope: str
    columns: list[ColumnResponse]
    withheld: list[str]


class DatasetList(Strict):
    items: list[DatasetResponse]


class ExportCreate(Strict):
    """Without columns, every column that is not sensitive is included."""

    dataset: Key
    format: ExportFormat
    purpose: Purpose
    columns: list[Key] = Field(default_factory=list, max_length=100)


class ExportDecision(Strict):
    note: Note


class ExportResponse(Strict):
    id: uuid.UUID
    dataset: str
    dataset_label: str
    columns: list[str]
    format: ExportFormat
    purpose: str
    sensitivity: Sensitivity
    row_count: int
    personal_records: int
    approval_required: bool
    status: ExportStatus
    requested_by_id: uuid.UUID
    approved_by_id: uuid.UUID | None
    declined_by_id: uuid.UUID | None
    decision_note: str
    created_at: datetime
    decided_at: datetime | None
    expires_at: datetime
    file_size: int | None
    download_count: int


class ExportList(Strict):
    items: list[ExportResponse]
    next_cursor: str | None

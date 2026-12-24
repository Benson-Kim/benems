from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import StringConstraints

from apps.identity.api.endpoints import CursorResponse
from apps.identity.api.schemas import Strict

Key = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]


class PublicationStatus(StrEnum):
    DRAFT = "draft"
    PUBLISHED = "published"
    DISCARDED = "discarded"


class Figure(Strict):
    """``value`` is null when the figure is hidden; ``text`` is what to show either way."""

    label: str
    value: int | None
    text: str


class FigureTable(Strict):
    key: str
    title: str
    definition: str
    cells: list[Figure]


class PublicFigures(Strict):
    source: str
    title: str
    coverage: str
    definition_version: str
    as_of: datetime
    published_at: datetime | None
    total: Figure
    tables: list[FigureTable]


class PublicFiguresList(Strict):
    smallest_group: int
    items: list[PublicFigures]


class PublicationCreate(Strict):
    source: Key


class PublicationResponse(Strict):
    id: uuid.UUID
    status: PublicationStatus
    prepared_by_id: uuid.UUID
    published_by_id: uuid.UUID | None
    expires_at: datetime | None
    figures: PublicFigures


class PublicationList(CursorResponse):
    items: list[PublicationResponse]


class SourceResponse(Strict):
    key: str
    title: str
    coverage: str
    definition_version: str


class SourceList(Strict):
    items: list[SourceResponse]

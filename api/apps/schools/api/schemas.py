from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from apps.identity.api.endpoints import Changes, CursorResponse, Search, optional, text
from apps.identity.api.schemas import CursorQuery, Strict
from apps.schools.models import SchoolCategory


class SchoolCreate(Strict):
    code: Annotated[str, text(32, required=True)]
    name: Annotated[str, text(128, required=True)]
    category: SchoolCategory
    county: Annotated[str, text(64)] = ""
    school_type: Annotated[str, text(64)] = ""


class SchoolUpdate(Changes):
    name: Annotated[str, text(128, required=True)] = optional()
    category: SchoolCategory = optional()
    county: Annotated[str, text(64)] = optional()
    school_type: Annotated[str, text(64)] = optional()


class SchoolQuery(CursorQuery):
    search: Search = ""
    archived: bool = False


class SchoolResponse(Strict):
    id: uuid.UUID
    version: int
    code: str
    name: str
    category: SchoolCategory
    county: str
    school_type: str
    archived_at: datetime | None
    archive_reason: str
    created_at: datetime
    updated_at: datetime


class SchoolPage(CursorResponse):
    items: list[SchoolResponse]

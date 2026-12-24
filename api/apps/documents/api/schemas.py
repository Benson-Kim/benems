from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import StringConstraints

from apps.documents.domain.kinds import FileKind, Refusal
from apps.documents.domain.purposes import Purpose
from apps.identity.api.endpoints import CursorResponse
from apps.identity.api.schemas import CursorQuery, Strict
from apps.identity.domain.roles import ScopeType

FileName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
SubjectType = Annotated[str, StringConstraints(pattern=r"^[a-z_]{0,32}$")]


class DocumentStatus(StrEnum):
    AWAITING_UPLOAD = "awaiting_upload"
    UPLOADING = "uploading"
    QUEUED = "queued"
    PROCESSING = "processing"
    AVAILABLE = "available"
    REJECTED = "rejected"
    FAILED = "failed"


class DocumentCreate(Strict):
    """Name the record the file belongs to, or a scope when there is no record."""

    purpose: Purpose
    file_name: FileName
    subject_type: SubjectType = ""
    subject_id: uuid.UUID | None = None
    scope_type: ScopeType | None = None
    scope_id: uuid.UUID | None = None


class DocumentQuery(CursorQuery):
    purpose: Purpose
    subject_type: SubjectType = ""
    subject_id: uuid.UUID | None = None
    scope_type: ScopeType | None = None
    scope_id: uuid.UUID | None = None


class DocumentResponse(Strict):
    id: uuid.UUID
    purpose: Purpose
    file_name: str
    status: DocumentStatus
    refusal: Refusal | None
    kind: FileKind | None
    size: int | None
    subject_type: str
    subject_id: uuid.UUID | None
    scope_type: ScopeType
    scope_id: uuid.UUID | None
    created_by_id: uuid.UUID
    created_at: datetime
    available_at: datetime | None


class DocumentList(CursorResponse):
    items: list[DocumentResponse]


class DownloadTokenResponse(Strict):
    token: str
    expires_at: datetime


class DownloadRequest(Strict):
    token: Annotated[str, StringConstraints(min_length=20, max_length=128)]

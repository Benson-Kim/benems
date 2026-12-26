from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import StringConstraints

from apps.identity.api.schemas import PagedResponse, Reason, Strict

SubjectKind = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z_]{0,31}$")]
ErasureStatus = Literal["requested", "approved", "recorded", "completed", "rejected", "blocked_by_legal_hold"]
ReleaseStatus = Literal["pending", "approved", "rejected", "expired"]


class SubjectRequest(Strict):
    subject_kind: SubjectKind
    subject_id: uuid.UUID
    reason: Reason


class ErasureResponse(Strict):
    id: uuid.UUID
    subject_kind: str
    subject_id: uuid.UUID
    reason: str
    status: ErasureStatus
    status_reason: str
    requested_by_id: uuid.UUID
    decided_by_id: uuid.UUID | None
    created_at: datetime
    decided_at: datetime | None
    completed_at: datetime | None


class ErasureListResponse(PagedResponse):
    items: list[ErasureResponse]


class LegalHoldResponse(Strict):
    id: uuid.UUID
    subject_kind: str
    subject_id: uuid.UUID
    reason: str
    placed_by_id: uuid.UUID | None
    placed_at: datetime
    released_by_id: uuid.UUID | None
    released_at: datetime | None


class LegalHoldListResponse(PagedResponse):
    items: list[LegalHoldResponse]


class AccountReleaseCreate(Strict):
    user_id: uuid.UUID
    reason: Reason
    after_review: bool = False


class AccountReleaseResponse(Strict):
    id: uuid.UUID
    user_id: uuid.UUID
    reason: str
    status: ReleaseStatus
    requested_by_id: uuid.UUID
    decided_by_id: uuid.UUID | None
    created_at: datetime
    expires_at: datetime
    after_review: bool
    decided_at: datetime | None


class AccountReleaseListResponse(PagedResponse):
    items: list[AccountReleaseResponse]

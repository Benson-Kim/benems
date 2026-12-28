from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Any, ClassVar

from pydantic import Field

from apps.identity.api.endpoints import CursorResponse
from apps.identity.api.schemas import CursorQuery, Strict
from apps.scholarships.api.schemas.common import (
    ChecklistKey,
    CycleCommandValue,
    CycleLabel,
    CycleStateValue,
    Patch,
    Record,
    ScoreVisibilityValue,
    UtcDatetime,
)
from apps.scholarships.domain.enums import ScoreVisibility
from apps.scholarships.domain.rules import MAX_CHECKLIST_KEYS, MAX_REQUIRED_REVIEWS

RequiredReviews = Annotated[int, Field(ge=1, le=MAX_REQUIRED_REVIEWS, strict=True)]
ChecklistKeys = Annotated[list[ChecklistKey], Field(max_length=MAX_CHECKLIST_KEYS)]


class ScholarshipCycleQuery(CursorQuery):
    state: CycleStateValue | None = None


class ScholarshipCycleCreate(Strict):
    label: CycleLabel
    opens_on: date | None = None
    closes_on: date | None = None
    min_required_reviews: RequiredReviews = 1
    required_checklist_keys: ChecklistKeys = Field(default_factory=list)
    owner_committee_id: uuid.UUID | None = None
    score_visibility_policy: ScoreVisibilityValue = ScoreVisibility.BLIND_UNTIL_RECOMMENDATION_SUBMITTED


class ScholarshipCyclePatch(Patch):
    CLEARABLE: ClassVar[frozenset[str]] = frozenset({"opens_on", "closes_on", "owner_committee_id"})

    label: CycleLabel | None = None
    opens_on: date | None = None
    closes_on: date | None = None
    min_required_reviews: RequiredReviews | None = None
    required_checklist_keys: ChecklistKeys | None = None
    owner_committee_id: uuid.UUID | None = None
    score_visibility_policy: ScoreVisibilityValue | None = None

    def changes(self) -> dict[str, Any]:
        return self.sent(
            "label",
            "opens_on",
            "closes_on",
            "min_required_reviews",
            "required_checklist_keys",
            "owner_committee_id",
            "score_visibility_policy",
        )


class ScholarshipCycleStateChange(Strict):
    action: CycleCommandValue


class ScholarshipCycleResponse(Record):
    id: uuid.UUID
    label: str
    state: CycleStateValue
    opens_on: date | None
    closes_on: date | None
    min_required_reviews: int
    required_checklist_keys: list[str]
    owner_committee_id: uuid.UUID | None
    score_visibility_policy: ScoreVisibilityValue
    active_rubric_version_id: uuid.UUID | None
    opened_at: UtcDatetime | None
    version: int
    created_at: UtcDatetime
    updated_at: UtcDatetime


class ScholarshipCycleListResponse(CursorResponse):
    items: list[ScholarshipCycleResponse]


class ScholarshipCycleReceipt(Record):
    id: uuid.UUID
    state: CycleStateValue
    version: int


class ScholarshipOpenCycle(Record):
    id: uuid.UUID
    label: str
    opens_on: date | None
    closes_on: date | None


class ScholarshipWorkloadRow(Record):
    reviewer_id: uuid.UUID
    reviewer_name: str
    open_assignments: int


class ScholarshipSummaryResponse(Record):
    decisions_enabled: bool = Field(description="Whether the server accepts decisions yet.")
    as_of: date = Field(description="The programme's calendar day the counts are for.")
    open_cycle: ScholarshipOpenCycle | None
    in_review: int
    decision_ready: int
    active_holders: int
    active_incomplete_dates: int
    workload: list[ScholarshipWorkloadRow]

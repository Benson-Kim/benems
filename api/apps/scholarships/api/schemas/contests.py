"""An applicant's result in words of their own, and requests that a person look at it again."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Literal

from pydantic import Field

from apps.identity.api.endpoints import CursorResponse
from apps.identity.api.schemas import CursorQuery, Strict
from apps.scholarships.api.schemas.common import (
    ContestStateValue,
    FactCategoryValue,
    GateOutcomeValue,
    LongText,
    Record,
    UtcDatetime,
)


class PortalScholarshipCriterion(Record):
    category: FactCategoryValue
    weight_bps: int


class PortalScholarshipContest(Record):
    state: ContestStateValue
    submitted_at: UtcDatetime
    due_on: date
    resolution_note: str


class PortalScholarshipEligibilityResponse(Record):
    """Never a score, a limit, a rank or a rule."""

    evaluation_id: uuid.UUID | None
    outcome: GateOutcomeValue | None = Field(description="Null while no rules have judged the application.")
    details_removed: bool = Field(description="The applicant's personal data was erased, and with it the reasons.")
    reasons: list[FactCategoryValue]
    criteria: list[PortalScholarshipCriterion]
    evaluated_at: UtcDatetime | None
    can_contest: bool
    contest: PortalScholarshipContest | None


class PortalScholarshipContestCreate(Strict):
    evaluation_id: uuid.UUID
    reasons: Annotated[list[FactCategoryValue], Field(max_length=20)] = Field(default_factory=list)
    statement: LongText


class ScholarshipContestReceipt(Record):
    id: uuid.UUID
    application_id: uuid.UUID
    state: ContestStateValue
    due_on: date
    version: int


class ScholarshipContestQuery(CursorQuery):
    state: ContestStateValue | None = None


class ScholarshipContestAnswer(Strict):
    outcome: Literal["upheld", "reassessed"] = Field(
        description="Upheld keeps the result. Reassessed judges the application again from its facts as they are now."
    )
    note: LongText


class ScholarshipContestItem(ScholarshipContestReceipt):
    reference_code: str
    cycle_label: str
    graduate_name: str
    outcome: GateOutcomeValue
    details_removed: bool = Field(
        description="The applicant's personal data was erased, and with it what they asked about."
    )
    reasons: list[FactCategoryValue]
    statement: str
    resolution_note: str
    submitted_at: UtcDatetime
    adjudicated_at: UtcDatetime | None


class ScholarshipContestListResponse(CursorResponse):
    items: list[ScholarshipContestItem]

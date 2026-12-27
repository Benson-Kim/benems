from __future__ import annotations

import uuid
from datetime import date

from pydantic import Field

from apps.identity.api.schemas import Strict
from apps.scholarships.api.schemas.common import (
    ApplicationStateValue,
    AssignmentCommandValue,
    AssignmentStateValue,
    AwardStateValue,
    DatePrecisionValue,
    DecisionSourceValue,
    LongText,
    OutcomeValue,
    ReasonText,
    RecommendationValue,
    Record,
    UtcDatetime,
    Version,
)


class ScholarshipAssignmentChange(Strict):
    action: AssignmentCommandValue
    reviewer_id: uuid.UUID
    reason: ReasonText | None = Field(default=None, description="Needed to remove a reviewer.")


class ScholarshipConflictCreate(Strict):
    reason: ReasonText
    expected_application_version: Version


class ScholarshipRecusalCreate(Strict):
    reason: ReasonText


class ScholarshipReviewCreate(Strict):
    recommendation: RecommendationValue
    rationale: LongText
    case_revision: Version
    expected_application_version: Version


class ScholarshipDecisionCreate(Strict):
    outcome: OutcomeValue
    reason: LongText
    case_revision: Version
    supporting_review_id: uuid.UUID


class ScholarshipAssignmentItem(Record):
    id: uuid.UUID
    reviewer_id: uuid.UUID
    reviewer_name: str
    state: AssignmentStateValue
    assigned_at: UtcDatetime
    conflict_declared_at: UtcDatetime | None
    conflict_reason: str
    removed_at: UtcDatetime | None
    removal_reason: str
    version: int


class ScholarshipEligibleReviewer(Record):
    user_id: uuid.UUID
    name: str


class ScholarshipAssignmentListResponse(Record):
    items: list[ScholarshipAssignmentItem]
    eligible_reviewers: list[ScholarshipEligibleReviewer] = Field(
        description="People who can be assigned. Empty for anyone who cannot assign reviewers."
    )


class ScholarshipReviewItem(Record):
    id: uuid.UUID
    assignment_id: uuid.UUID
    reviewer_id: uuid.UUID
    reviewer_name: str
    revision_number: int
    is_current: bool
    may_follow_a_score: bool = Field(
        description="The reviewer had recommended before, and so could already read a score of this application."
    )
    recommendation: RecommendationValue
    rationale: str
    submitted_at: UtcDatetime


class ScholarshipAssignmentReceipt(Record):
    """``version`` is the version of the record that If-Match named."""

    application_id: uuid.UUID
    application_state: ApplicationStateValue
    application_version: int
    assignment_id: uuid.UUID
    assignment_state: AssignmentStateValue
    assignment_version: int
    reviewer_id: uuid.UUID
    version: int


class ScholarshipRecusalReceipt(Record):
    """``version`` is the version of the application, which If-Match named."""

    id: uuid.UUID
    application_id: uuid.UUID
    user_id: uuid.UUID
    version: int


class ScholarshipReviewReceipt(Record):
    """``version`` is the version of the assignment, which If-Match named."""

    id: uuid.UUID
    application_id: uuid.UUID
    application_state: ApplicationStateValue
    application_version: int
    assignment_id: uuid.UUID
    revision_number: int
    version: int


class ScholarshipDecisionItem(Record):
    id: uuid.UUID
    revision_number: int
    outcome: OutcomeValue
    decided_by_id: uuid.UUID | None
    decided_by_name: str
    decided_at: UtcDatetime | None
    decided_on: date | None
    date_precision: DatePrecisionValue
    source: DecisionSourceValue
    supporting_review_id: uuid.UUID | None
    supersedes_id: uuid.UUID | None
    reason: str


class ScholarshipDecisionListResponse(Record):
    items: list[ScholarshipDecisionItem]


class ScholarshipDecisionReceipt(Record):
    """``version`` is the version of the application, which If-Match named."""

    id: uuid.UUID
    application_id: uuid.UUID
    application_state: ApplicationStateValue
    outcome: OutcomeValue
    revision_number: int
    award_state: AwardStateValue | None
    version: int

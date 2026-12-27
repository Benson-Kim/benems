from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Any, ClassVar, Literal

from pydantic import Field, StringConstraints

from apps.identity.api.endpoints import CursorResponse
from apps.identity.api.schemas import CursorQuery, Strict
from apps.scholarships.api.schemas.awards import ScholarshipAwardBrief
from apps.scholarships.api.schemas.common import (
    ApplicationCommandValue,
    ApplicationSourceValue,
    ApplicationStateValue,
    ChecklistKey,
    ChecklistStatusValue,
    CourseLabel,
    EvidenceRef,
    OpenQuestionValue,
    Patch,
    ReasonText,
    ReconsiderationAwardActionValue,
    Record,
    RevisionKindValue,
    UtcDatetime,
)
from apps.scholarships.api.schemas.reviews import ScholarshipAssignmentItem, ScholarshipReviewItem
from apps.scholarships.domain.rules import MAX_CHECKLIST_KEYS

SearchText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class ScholarshipApplicationQuery(CursorQuery):
    search: SearchText | None = None
    cycle_id: uuid.UUID | None = None
    state: ApplicationStateValue | None = None
    graduate_id: uuid.UUID | None = None
    assigned_to_me: bool = False
    sort: Literal["-created_at", "created_at", "reference_code", "-reference_code"] = "-created_at"


class ScholarshipApplicationCreate(Strict):
    cycle_id: uuid.UUID
    graduate_id: uuid.UUID
    course_label: CourseLabel
    enrollment_id: uuid.UUID | None = None
    predecessor_application_id: uuid.UUID | None = None


class ScholarshipChecklistChange(Strict):
    item_key: ChecklistKey
    status: ChecklistStatusValue
    evidence_ref: EvidenceRef | None = None


class ScholarshipApplicationPatch(Patch):
    CLEARABLE: ClassVar[frozenset[str]] = frozenset({"enrollment_id", "predecessor_application_id"})

    course_label: CourseLabel | None = None
    enrollment_id: uuid.UUID | None = None
    predecessor_application_id: uuid.UUID | None = None
    checklist: Annotated[list[ScholarshipChecklistChange], Field(max_length=MAX_CHECKLIST_KEYS)] | None = None
    summary: ReasonText = Field(description="What changed and why, kept in the application's history.")
    is_material: bool = Field(
        default=False,
        description="Ask reviewers to look again at a change the server would not count as material by itself. "
        "The request must change something.",
    )

    def changes(self) -> dict[str, Any]:
        return self.sent("course_label", "enrollment_id", "predecessor_application_id")


class ScholarshipApplicationTransition(Strict):
    action: ApplicationCommandValue
    reason: ReasonText | None = Field(
        default=None,
        description="Needed for every step but SUBMIT. "
        "The graduate reads a request for information, and the reason a case was withdrawn.",
    )
    is_material: bool = Field(
        default=True,
        description="With RECORD_INFORMATION: reviewers look again unless this is false.",
    )


class ScholarshipReconsideration(Strict):
    reason: ReasonText
    award_action: ReconsiderationAwardActionValue


class ScholarshipApplicationReceipt(Record):
    id: uuid.UUID
    reference_code: str
    state: ApplicationStateValue
    current_revision: int
    current_material_revision: int
    version: int


class ScholarshipApplicationItem(Record):
    id: uuid.UUID
    reference_code: str
    cycle_id: uuid.UUID
    cycle_label: str
    graduate_id: uuid.UUID
    graduate_name: str
    course_label: str
    state: ApplicationStateValue
    received_on: date | None
    is_assigned_to_me: bool
    version: int
    created_at: UtcDatetime
    updated_at: UtcDatetime


class ScholarshipApplicationListResponse(CursorResponse):
    items: list[ScholarshipApplicationItem]


class ScholarshipChecklistItem(Record):
    item_key: str
    is_required: bool
    status: ChecklistStatusValue
    evidence_ref: str
    verified_by_name: str
    verified_at: UtcDatetime | None


class ScholarshipRevisionItem(Record):
    revision_number: int
    kind: RevisionKindValue
    is_material: bool
    course_label: str
    summary: str
    created_by_name: str
    created_at: UtcDatetime


class ScholarshipViewer(Record):
    """What this page may offer the caller. The server checks each action again."""

    can_manage: bool
    can_recommend: bool
    can_decide: bool
    can_reconsider: bool
    can_view_decisions: bool
    reviewed_this_case: bool
    assignment_id: uuid.UUID | None
    assignment_version: int | None


class ScholarshipApplicationDetailResponse(Record):
    id: uuid.UUID
    reference_code: str
    cycle_id: uuid.UUID
    cycle_label: str
    min_required_reviews: int
    graduate_id: uuid.UUID
    graduate_name: str
    enrollment_id: uuid.UUID | None
    enrollment_label: str
    course_label: str
    state: ApplicationStateValue
    source: ApplicationSourceValue
    current_revision: int
    current_material_revision: int
    received_on: date | None
    predecessor_application_id: uuid.UUID | None
    withdrawal_reason: str
    decisions_enabled: bool
    open_question: OpenQuestionValue = Field(
        description="Whether something must be settled before a decision. None for whoever owes a recommendation."
    )
    checklist: list[ScholarshipChecklistItem]
    revisions: list[ScholarshipRevisionItem]
    assignments: list[ScholarshipAssignmentItem]
    reviews: list[ScholarshipReviewItem]
    award: ScholarshipAwardBrief | None
    viewer: ScholarshipViewer
    version: int
    created_at: UtcDatetime
    updated_at: UtcDatetime

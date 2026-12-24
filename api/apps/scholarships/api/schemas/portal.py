"""What a graduate may send and see. Nothing here names a member of staff or says how a case is being judged."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Any, ClassVar, Literal

from pydantic import Field, WithJsonSchema

from apps.identity.api.endpoints import CursorResponse
from apps.identity.api.schemas import CursorQuery, Strict
from apps.scholarships.api.schemas.common import (
    AwardActionValue,
    AwardStateValue,
    ChecklistStatusValue,
    CourseLabel,
    Patch,
    ReasonText,
    Record,
    UtcDatetime,
)
from apps.scholarships.api.schemas.cycles import ScholarshipOpenCycle
from apps.scholarships.domain.enums import ApplicationState

PortalState = Annotated[
    ApplicationState,
    WithJsonSchema(
        {
            "type": "string",
            "enum": [state.value for state in ApplicationState if state != ApplicationState.DECISION_READY],
        }
    ),
]


class PortalScholarshipApplicationQuery(CursorQuery):
    graduate_id: uuid.UUID | None = None


class PortalScholarshipApplicationCreate(Strict):
    cycle_id: uuid.UUID
    graduate_id: uuid.UUID
    course_label: CourseLabel
    enrollment_id: uuid.UUID | None = None
    predecessor_application_id: uuid.UUID | None = None


class PortalScholarshipApplicationPatch(Patch):
    CLEARABLE: ClassVar[frozenset[str]] = frozenset({"enrollment_id", "predecessor_application_id"})

    course_label: CourseLabel | None = None
    enrollment_id: uuid.UUID | None = None
    predecessor_application_id: uuid.UUID | None = None
    summary: ReasonText = Field(description="What changed and why.")
    is_material: bool = False

    def changes(self) -> dict[str, Any]:
        return self.sent("course_label", "enrollment_id", "predecessor_application_id")


class PortalScholarshipApplicationTransition(Strict):
    action: Literal["SUBMIT", "WITHDRAW"]
    reason: ReasonText | None = Field(default=None, description="Needed to withdraw.")


class PortalScholarshipApplicationReceipt(Record):
    id: uuid.UUID
    reference_code: str
    state: PortalState
    current_revision: int
    version: int


class PortalScholarshipChecklistItem(Record):
    item_key: str
    is_required: bool
    status: ChecklistStatusValue


class PortalScholarshipAward(Record):
    state: AwardStateValue
    starts_on: date | None
    ends_on: date | None
    amount_minor: int | None
    currency: str
    conditions: str


class PortalScholarshipApplicationResponse(Record):
    id: uuid.UUID
    reference_code: str
    graduate_id: uuid.UUID
    cycle_id: uuid.UUID
    cycle_label: str
    course_label: str
    enrollment_id: uuid.UUID | None
    predecessor_application_id: uuid.UUID | None
    state: PortalState
    current_revision: int
    received_on: date | None
    withdrawal_reason: str
    information_request: str = Field(description="What the programme is waiting for, while it is waiting.")
    checklist: list[PortalScholarshipChecklistItem]
    award: PortalScholarshipAward | None
    version: int
    created_at: UtcDatetime


class PortalScholarshipGraduate(Record):
    id: uuid.UUID
    name: str


class PortalScholarshipApplicationListResponse(CursorResponse):
    items: list[PortalScholarshipApplicationResponse]
    graduates: list[PortalScholarshipGraduate]
    open_cycles: list[ScholarshipOpenCycle]
    is_preview: bool = Field(description="Someone else is looking at this graduate's page, so nothing can be changed.")


class PortalScholarshipAwardStep(Record):
    sequence: int
    action: AwardActionValue
    state: AwardStateValue
    at: UtcDatetime


class PortalScholarshipAwardHistoryResponse(CursorResponse):
    items: list[PortalScholarshipAwardStep]

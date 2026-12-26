from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import Field, model_validator

from apps.identity.api.endpoints import CursorResponse, optional
from apps.identity.api.schemas import CursorQuery, Strict
from apps.missions.api.schemas import common as c
from apps.missions.api.schemas.events import EventResponse, EventUpdate
from apps.missions.domain.enums import ScheduleSubject
from apps.missions.domain.rules import MAX_CHANGES, MAX_SHIFT_DAYS

CycleYear = Annotated[int, Field(ge=2000, le=2100)]


class MissionQuery(CursorQuery):
    phase: c.EventPhaseValue | None = None
    search: c.SearchText = ""
    archived: bool = False


class MissionCreate(Strict):
    title: c.Title
    occurrence_code: c.OccurrenceCode = Field(description="Such as MT-2027. It cannot be changed afterwards.")
    cycle_label: Annotated[c.Edition, Field(min_length=1)]
    cycle_year: CycleYear
    edition: c.Edition = ""
    owner_id: uuid.UUID | None = None
    us_liaison_id: uuid.UUID | None = None
    kenya_coordinator_id: uuid.UUID | None = None
    starts_on: date | None = Field(default=None, description="The arrival.")
    ends_on: date | None = Field(default=None, description="The departure.")
    venue: c.Venue = ""


class MissionUpdate(EventUpdate):
    cycle_label: Annotated[c.Edition, Field(min_length=1)] = optional()
    us_liaison_id: uuid.UUID | None = None
    kenya_coordinator_id: uuid.UUID | None = None


class MissionSummary(EventResponse):
    occurrence_code: str
    cycle_label: str
    cycle_year: int
    us_liaison_id: uuid.UUID | None
    us_liaison_name: str
    kenya_coordinator_id: uuid.UUID | None
    kenya_coordinator_name: str
    programme_revision: int


class MissionPage(CursorResponse):
    items: list[MissionSummary]


class ApprovalResponse(Strict):
    id: uuid.UUID
    category: c.ApprovalCategoryValue
    outcome: c.ApprovalOutcomeValue
    programme_revision: int
    decided_by_id: uuid.UUID | None
    decided_at: datetime


class ApprovalStatusResponse(Strict):
    category: c.ApprovalCategoryValue
    current: ApprovalResponse | None = Field(description="The latest decision about the plan as it stands.")
    previous: ApprovalResponse | None = Field(description="The latest decision about an earlier plan.")
    can_decide: bool


class PlanResponse(Strict):
    readiness: c.ReadinessValue
    unmet: list[c.GateValue]
    approvals: list[ApprovalStatusResponse]
    retreat_id: uuid.UUID | None


class MissionResponse(MissionSummary):
    plan: PlanResponse | None = Field(description="Null for someone who sees the trip but not its activities.")
    can_reschedule: bool
    can_plan_counts: bool
    can_export: bool


class EventMove(Strict):
    kind: Literal[ScheduleSubject.EVENT]
    id: uuid.UUID
    version: int = Field(ge=1)
    starts_on: date | None = None
    ends_on: date | None = None


class RetreatDayMove(Strict):
    kind: Literal[ScheduleSubject.RETREAT_DAY]
    id: uuid.UUID
    version: int = Field(ge=1)
    local_date: date | None


class RetreatSessionMove(Strict):
    kind: Literal[ScheduleSubject.RETREAT_SESSION]
    id: uuid.UUID
    version: int = Field(ge=1)
    start_time: c.LocalTime | None = None
    end_time: c.LocalTime | None = None


ScheduleMove = Annotated[EventMove | RetreatDayMove | RetreatSessionMove, Field(discriminator="kind")]


class MissionReschedule(Strict):
    """Either shift_days, to move the whole programme, or changes, to move the named parts."""

    shift_days: int | None = Field(default=None, ge=-MAX_SHIFT_DAYS, le=MAX_SHIFT_DAYS)
    changes: list[ScheduleMove] = Field(default_factory=list, max_length=MAX_CHANGES)

    @model_validator(mode="after")
    def _one_of_them(self) -> MissionReschedule:
        if (self.shift_days is None) == (not self.changes):
            raise ValueError("Send either shift_days or changes.")
        if self.shift_days == 0:
            raise ValueError("shift_days cannot be 0.")
        if any(len(move.model_fields_set) <= 3 for move in self.changes):
            raise ValueError("Each change must say what moves.")
        return self


class ApprovalPage(CursorResponse):
    items: list[ApprovalResponse]


class PlanDecision(Strict):
    category: c.ApprovalCategoryValue
    outcome: c.ApprovalOutcomeValue


class ScheduleChangeResponse(Strict):
    id: uuid.UUID
    programme_revision: int
    subject_kind: c.ScheduleSubjectValue
    subject_id: uuid.UUID
    field: c.ScheduleFieldValue
    from_value: str
    to_value: str
    changed_by_id: uuid.UUID | None
    changed_at: datetime


class ScheduleChangePage(CursorResponse):
    items: list[ScheduleChangeResponse]


class PackCreate(Strict):
    purpose: c.Purpose


class PackResponse(Strict):
    id: uuid.UUID
    event_id: uuid.UUID
    purpose: str
    programme_revision: int
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    download_count: int
    is_open: bool = Field(description="Whether it can be downloaded now.")


class PackPage(CursorResponse):
    items: list[PackResponse]


class VisitQuery(CursorQuery):
    archived: bool = False


class VisitCreate(Strict):
    school_id: uuid.UUID
    title: c.Edition = Field(default="", description="Empty: the name of the school.")
    owner_id: uuid.UUID | None = None
    contact_member_id: uuid.UUID | None = None
    visit_date: date | None = None
    local_time: c.LocalTime | None = None
    venue: c.Venue = ""
    planned_count: c.Count | None = None


class VisitUpdate(EventUpdate):
    contact_member_id: uuid.UUID | None = None
    confirmation: c.SchoolConfirmationValue = optional()
    confirmation_reference: c.ConfirmationReference = optional()
    planned_count: c.Count | None = Field(default=None, description="Starts a new revision of the plan.")
    actual_count: c.Count | None = None


class VisitResponse(EventResponse):
    school_id: uuid.UUID
    school_name: str
    contact_member_id: uuid.UUID | None
    contact_name: str
    confirmation: c.SchoolConfirmationValue
    confirmation_reference: str
    planned_count: int | None
    actual_count: int | None
    can_plan_counts: bool


class VisitPage(CursorResponse):
    items: list[VisitResponse]

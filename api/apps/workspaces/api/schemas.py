from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field

from apps.identity.api.endpoints import Changes, CursorResponse, optional, text
from apps.identity.api.schemas import CursorQuery, Strict
from apps.identity.domain.roles import Role, SensitivityTier
from apps.workspaces.domain.offices import MIN_QUORUM, GovernanceKind, Office
from apps.workspaces.domain.quorum import Choice, MotionCategory, MotionStatus, Threshold
from apps.workspaces.domain.sharing import (
    MAX_GUEST_DAYS,
    MAX_LINK_DAYS,
    MAX_LOAD_CHECK,
    MIN_LOAD_CHECK,
    AccessMode,
    ContactChannel,
    LinkKind,
    PinnableType,
    ResourceType,
    WindowState,
)
from apps.workspaces.models import MAX_NOTE

Note = Annotated[str, text(MAX_NOTE)]
RequiredNote = Annotated[str, text(MAX_NOTE, required=True)]
Title = Annotated[str, text(200, required=True)]
People = Annotated[list[uuid.UUID], Field(min_length=1, max_length=MAX_LOAD_CHECK)]
LinkState = Literal["proposed", "source_approved", "active", "revoked", "expired"]


class WorkspaceCreate(Strict):
    code: Annotated[str, text(32, required=True, pattern=r"^[A-Za-z][A-Za-z0-9]*(-[A-Za-z0-9]+)*$")]
    slug: Annotated[str, text(64, required=True, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
    name: Annotated[str, text(128, required=True)]
    governance_kind: GovernanceKind
    parent_workspace_id: uuid.UUID | None = Field(
        default=None, description="The committee a working group belongs to; empty for any other kind."
    )
    charter_summary: Annotated[str, text(2000)] = ""
    quorum_count: int = Field(default=MIN_QUORUM, ge=MIN_QUORUM, le=500)
    requires_dual_control_finance: bool = True
    is_safeguarding_compartment: bool = Field(
        default=False, description="Only people cleared for this one committee can open it. It can never change."
    )
    default_sensitivity_tier: SensitivityTier = SensitivityTier.STANDARD
    mandate_valid_until: AwareDatetime | None = Field(default=None, description="Needed for a working group only.")


class WorkspaceResponse(Strict):
    id: uuid.UUID
    version: int
    code: str
    slug: str
    name: str
    governance_kind: GovernanceKind
    parent_workspace_id: uuid.UUID | None
    charter_summary: str
    quorum_count: int
    requires_dual_control_finance: bool
    is_safeguarding_compartment: bool
    default_sensitivity_tier: SensitivityTier
    mandate_valid_until: datetime | None
    archived_at: datetime | None
    archive_reason: str
    created_at: datetime
    updated_at: datetime


class WorkspacePage(CursorResponse):
    items: list[WorkspaceResponse]


class OwnWorkspaceResponse(Strict):
    grant_id: uuid.UUID = Field(description="Send it as X-Active-Grant-Id to work in this committee.")
    role: Role
    workspace_id: uuid.UUID
    code: str
    slug: str
    name: str
    governance_kind: GovernanceKind
    is_safeguarding_compartment: bool
    office: Office | None = Field(description="Empty for someone who may open the committee without a seat on it.")
    voting_member: bool
    is_guest: bool = Field(description="Only the records pinned to this access are open.")
    valid_until: datetime | None
    archived_at: datetime | None = Field(description="Set once the committee is closed. Its records stay readable.")


class OwnWorkspaceList(Strict):
    items: list[OwnWorkspaceResponse]


class MemberAppoint(Strict):
    user_id: uuid.UUID
    office: Office
    role: Role | None = Field(default=None, description="Left out, the usual role of the office.")
    voting_member: bool | None = Field(default=None, description="Left out, everyone but an observer votes.")
    seconded_by_id: uuid.UUID | None = None
    valid_until: AwareDatetime | None = None
    note: Note = ""


class MemberRemove(Strict):
    note: RequiredNote


class MemberResponse(Strict):
    id: uuid.UUID
    workspace_id: uuid.UUID
    user_id: uuid.UUID
    name: str | None = Field(description="Empty where you may not see the names of ordinary members.")
    office: Office
    role: Role
    voting_member: bool
    valid_until: datetime | None
    created_at: datetime
    ended_at: datetime | None


class RosterResponse(Strict):
    items: list[MemberResponse]
    others_with_access: int = Field(description="People who can open the committee without sitting on it.")


class MotionCreate(Strict):
    title: Title
    body: Annotated[str, text(8000)] = ""
    category: MotionCategory = MotionCategory.GENERAL
    threshold: Threshold = Threshold.SIMPLE


class VoteCreate(Strict):
    choice: Choice


class MotionClose(Strict):
    outcome: Literal["decide", "withdraw"] = Field(
        description="decide lets the votes settle it; withdraw takes it back without a decision."
    )


class TallyResponse(Strict):
    in_favour: int
    against: int
    abstained: int


class MotionResponse(Strict):
    id: uuid.UUID
    version: int
    workspace_id: uuid.UUID
    title: str
    body: str
    category: MotionCategory
    threshold: Threshold
    status: MotionStatus
    tally: TallyResponse
    is_shared: bool = Field(description="Another committee showed you this, so who took part is left out.")
    moved_by_id: uuid.UUID | None
    moved_by_name: str | None
    finalized_by_name: str | None
    finalized_at: datetime | None
    own_choice: Choice | None
    recused_ids: list[uuid.UUID]
    created_at: datetime


class MotionPage(CursorResponse):
    items: list[MotionResponse]


class RecusalCreate(Strict):
    motion_id: uuid.UUID
    user_id: uuid.UUID | None = Field(
        default=None, description="Left out, yourself. A chair or secretary can name someone else."
    )
    reason: RequiredNote


class RecusalResponse(Strict):
    id: uuid.UUID
    motion_id: uuid.UUID
    user_id: uuid.UUID
    declared_by_id: uuid.UUID
    reason: str
    created_at: datetime


class WindowResponse(Strict):
    id: uuid.UUID
    version: int
    workspace_id: uuid.UUID
    school_id: uuid.UUID
    title: str
    note: str
    starts_at: datetime
    ends_at: datetime
    state: WindowState
    created_at: datetime
    updated_at: datetime


class LinkCreate(Strict):
    source_committee_id: uuid.UUID
    target_code: Annotated[str, text(32, required=True)]
    link_type: LinkKind
    resource_type: ResourceType | None = None
    resource_id: uuid.UUID | None = None
    purpose: RequiredNote
    days: int = Field(ge=1, le=MAX_LINK_DAYS)


class LinkRevoke(Strict):
    reason: Note = ""


class LinkResponse(Strict):
    id: uuid.UUID
    version: int
    link_type: LinkKind
    source_committee_id: uuid.UUID
    source_name: str
    target_committee_id: uuid.UUID
    target_name: str
    resource_type: ResourceType | None
    resource_id: uuid.UUID | None
    purpose: str
    status: LinkState
    proposed_by_id: uuid.UUID
    approved_by_source_id: uuid.UUID | None
    accepted_by_target_id: uuid.UUID | None
    expires_at: datetime
    revoked_at: datetime | None
    revocation_reason: str
    motion: MotionResponse | None = Field(description="The shared motion, while you may open it.")
    window: WindowResponse | None = Field(description="The shared school visit, while you may open it.")
    record_title: str | None = Field(description="What another shared record is called, while you may open it.")
    created_at: datetime


class LinkPage(CursorResponse):
    items: list[LinkResponse]


class GuestPinCreate(Strict):
    user_id: uuid.UUID
    resource_type: PinnableType
    resource_id: uuid.UUID
    access_mode: AccessMode = AccessMode.READ
    days: int = Field(default=MAX_GUEST_DAYS, ge=1, le=MAX_GUEST_DAYS)


class GuestPinResponse(Strict):
    id: uuid.UUID
    workspace_id: uuid.UUID
    user_id: uuid.UUID
    name: str
    resource_type: PinnableType
    resource_id: uuid.UUID
    access_mode: AccessMode
    valid_until: datetime | None
    created_at: datetime
    revoked_at: datetime | None


class GuestPinList(Strict):
    items: list[GuestPinResponse]


class PinnedRecordResponse(Strict):
    id: uuid.UUID
    workspace_name: str
    access_mode: AccessMode
    valid_until: datetime | None
    motion: MotionResponse | None
    window: WindowResponse | None


class PinnedRecordList(Strict):
    items: list[PinnedRecordResponse]


class SchoolChoiceQuery(Strict):
    search: Annotated[str, text(100)] = ""


class SchoolChoice(Strict):
    id: uuid.UUID
    name: str


class SchoolChoiceList(Strict):
    items: list[SchoolChoice]
    has_more: bool = Field(description="Search to find the others.")


class WindowQuery(Strict):
    starts_at: AwareDatetime
    ends_at: AwareDatetime


class BusySlotResponse(Strict):
    starts_at: datetime
    ends_at: datetime


class SchoolCalendarResponse(Strict):
    items: list[WindowResponse] = Field(description="Visits of your own committees and those shared with them.")
    busy: list[BusySlotResponse] = Field(description="When the school is busy with others, who are not named.")


class WindowCreate(Strict):
    workspace_id: uuid.UUID
    title: Title
    note: Note = ""
    starts_at: AwareDatetime
    ends_at: AwareDatetime


class WindowUpdate(Changes):
    title: Title = optional()
    note: Note = optional()
    starts_at: AwareDatetime = optional()
    ends_at: AwareDatetime = optional()
    state: WindowState = optional()


class ContactsCreate(Strict):
    workspace_id: uuid.UUID
    beneficiary_ids: People
    channel: ContactChannel
    contact_on: date


class ContactsResponse(Strict):
    recorded: int


class ContactCheckRequest(Strict):
    beneficiary_ids: Annotated[list[uuid.UUID], Field(min_length=MIN_LOAD_CHECK, max_length=MAX_LOAD_CHECK)]
    proposed_date: date


class ContactCheckResponse(Strict):
    total_checked: int = Field(description="How many different active people the group holds.")
    in_cooldown_count: int
    next_clear_date: date | None = Field(description="When the whole group can be contacted; empty if it can be now.")


class WorkspaceQuery(CursorQuery):
    pass

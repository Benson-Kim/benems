"""Strict request and response DTOs. Unknown fields are refused, so no request can mass-assign
server-owned fields such as is_staff, is_superuser, authorization_revision or approved_by."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, field_validator

from apps.identity.domain.roles import Role, SafeguardingClearance, ScopeType, SensitivityTier
from apps.identity.services.access_requests import MIN_REASON_LENGTH
from apps.identity.services.notices import EmailState
from apps.platform.domain.text import has_hidden_characters, is_app_path
from apps.platform.services.paging import MAX_CURSOR_LENGTH, MAX_OFFSET, MAX_PAGE_SIZE

Email = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
ScopeReference = Annotated[str, StringConstraints(strip_whitespace=True, max_length=128)]
AccessRequestKind = Literal["access", "renewal"]
AccessRequestStatus = Literal["submitted", "resolved", "declined"]
RecoveryStatus = Literal["pending", "approved", "rejected", "completed", "expired"]
SafeguardingAppointmentStatus = Literal["pending", "approved", "consumed", "expired", "rejected"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    @field_validator("*", mode="after")
    @classmethod
    def _no_hidden_characters(cls, value: object) -> object:
        if isinstance(value, str) and has_hidden_characters(value):
            raise ValueError("Text must not contain control or invisible formatting characters.")
        return value


class ErrorBody(Strict):
    code: str
    message: str
    details: dict[str, object] | None = None


class ErrorEnvelope(Strict):
    status: int
    error: ErrorBody
    request_id: str | None = None


class PageQuery(Strict):
    offset: int = Field(default=0, ge=0, le=MAX_OFFSET)
    limit: int = Field(default=50, ge=1, le=MAX_PAGE_SIZE)


class CursorQuery(Strict):
    """Query for a cursor-paged list: no cursor for the first page, then the previous page's next_cursor."""

    cursor: str | None = Field(default=None, min_length=1, max_length=MAX_CURSOR_LENGTH)
    limit: int = Field(default=50, ge=1, le=MAX_PAGE_SIZE)


class GrantQuery(PageQuery):
    user_id: uuid.UUID | None = None


class ScopeQuery(PageQuery):
    kind: ScopeType | None = None
    parent_id: uuid.UUID | None = None


class AccessRequestQuery(PageQuery):
    status: AccessRequestStatus | None = None


class PagedResponse(Strict):
    """``next_offset`` asks for the next page; it is null on the last one."""

    next_offset: int | None


class EmptyRequest(Strict):
    pass


class InvitationCreate(Strict):
    email: Email
    intended_role: Role
    scope_type: ScopeType
    scope_id: uuid.UUID | None = None
    scope_ref: ScopeReference = ""
    include_descendants: bool = False
    sensitivity_tier: SensitivityTier = SensitivityTier.STANDARD
    expires_in_hours: int = Field(default=48, ge=1, le=336)
    grant_valid_days: int | None = Field(
        default=None,
        ge=1,
        le=3650,
        description=(
            "How many days the access lasts once accepted. Access for an external guest or graduate facilitator lasts "
            "at most 90 days, which is also what it gets when nothing is sent."
        ),
    )
    reason: Reason


class InvitationAccept(Strict):
    token: Annotated[str, StringConstraints(min_length=16, max_length=128)]
    password: Annotated[str, StringConstraints(min_length=12, max_length=256)]
    display_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=150)] = ""


class GrantCreate(Strict):
    user_id: uuid.UUID
    role: Role
    scope_type: ScopeType
    scope_id: uuid.UUID | None = None
    scope_ref: ScopeReference = ""
    include_descendants: bool = False
    sensitivity_tier: SensitivityTier = SensitivityTier.STANDARD
    has_safeguarding_grant: bool = False
    valid_until: AwareDatetime | None = None
    reason: Reason


class RevokeRequest(Strict):
    reason: Reason


class RecoveryCreate(Strict):
    user_id: uuid.UUID
    reason: Reason


class AccessRequestCreate(Strict):
    kind: AccessRequestKind
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=MIN_REASON_LENGTH, max_length=1000)]
    path: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
    refusal: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""

    @field_validator("path")
    @classmethod
    def _path_inside_the_app(cls, value: str) -> str:
        if not is_app_path(value):
            raise ValueError("path must be a page path within the app.")
        return value


class DecisionRequest(Strict):
    note: Reason


class ScopeCreate(Strict):
    kind: ScopeType
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
    parent_id: uuid.UUID | None = None


class GrantResponse(Strict):
    id: uuid.UUID
    user_id: uuid.UUID
    user_name: str
    user_email: str | None = Field(description="Empty for someone who may see only the name.")
    role: Role
    scope_type: ScopeType
    scope_id: uuid.UUID | None
    scope_ref: str
    include_descendants: bool
    parent_event_id: uuid.UUID | None
    parent_event_ref: str
    sensitivity_tier: SensitivityTier
    has_safeguarding_grant: bool
    is_resource_pinned: bool = Field(description="Opens only the records it is pinned to, and no scope as a whole.")
    valid_from: datetime
    valid_until: datetime | None
    approved_by_id: uuid.UUID | None
    revoked_at: datetime | None
    created_at: datetime


class AccountQuery(Strict):
    search: str = Field(min_length=3, max_length=100)


class FoundAccount(Strict):
    id: uuid.UUID
    name: str
    email: str
    is_open: bool = Field(description="Only an open account can be given a role.")


class AccountListResponse(Strict):
    items: list[FoundAccount]


class GrantListResponse(PagedResponse):
    items: list[GrantResponse]


class SessionResponse(Strict):
    id: uuid.UUID
    created_at: datetime
    last_seen_at: datetime
    absolute_expires_at: datetime
    is_privileged: bool
    is_current: bool
    user_agent: str
    step_up_verified_at: datetime | None


class SessionListResponse(Strict):
    items: list[SessionResponse]


class RevokedCountResponse(Strict):
    revoked: int


class MeResponse(Strict):
    id: uuid.UUID
    email: str
    display_name: str
    member_id: str
    must_enroll_mfa: bool
    requires_passkey: bool
    mfa_enrolled_at: datetime | None
    grants: list[GrantResponse]
    # The live grant that started first (then the earliest created): a grant added or starting later never
    # displaces it, so the client's role stays put until this grant ends.
    primary_grant_id: uuid.UUID | None
    session: SessionResponse | None


class StepUpResponse(Strict):
    verified_at: datetime
    expires_at: datetime


class InvitationResponse(Strict):
    id: uuid.UUID
    email: str
    intended_role: Role
    scope_type: ScopeType
    scope_id: uuid.UUID | None
    scope_ref: str
    include_descendants: bool
    parent_event_id: uuid.UUID | None
    parent_event_ref: str
    sensitivity_tier: SensitivityTier
    grant_valid_days: int | None
    invited_by_id: uuid.UUID | None
    created_at: datetime
    expires_at: datetime
    consumed_at: datetime | None
    revoked_at: datetime | None
    email_state: EmailState | None


class InvitationListResponse(PagedResponse):
    items: list[InvitationResponse]


class AcceptedInvitationResponse(Strict):
    user_id: uuid.UUID
    email: str
    must_enroll_mfa: bool


class RecoveryResponse(Strict):
    id: uuid.UUID
    user_id: uuid.UUID
    requested_by_id: uuid.UUID
    approved_by_id: uuid.UUID | None
    status: RecoveryStatus
    reason: str
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None
    completed_at: datetime | None


class RecoveryListResponse(PagedResponse):
    items: list[RecoveryResponse]


class SafeguardingAppointmentCreate(Strict):
    target_user_id: uuid.UUID
    scope_type: ScopeType
    scope_id: uuid.UUID | None = None
    clearance: SafeguardingClearance
    vetting_reference: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=128)]
    reason: Reason


class SafeguardingAppointmentResponse(Strict):
    id: uuid.UUID
    target_user_id: uuid.UUID
    scope_type: ScopeType
    scope_id: uuid.UUID | None
    clearance: SafeguardingClearance
    vetting_reference: str
    reason: str
    decision_note: str
    proposed_by_id: uuid.UUID
    approved_by_id: uuid.UUID | None = Field(description="Who decided it, whichever way.")
    status: SafeguardingAppointmentStatus
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None


class SafeguardingAppointmentListResponse(PagedResponse):
    items: list[SafeguardingAppointmentResponse]


class AccessRequestResponse(Strict):
    id: uuid.UUID
    requester_id: uuid.UUID
    requester_name: str
    requester_email: str
    kind: AccessRequestKind
    reason: str
    path: str
    refusal: str
    status: AccessRequestStatus
    decided_by_id: uuid.UUID | None
    decision_note: str
    created_at: datetime
    decided_at: datetime | None


class AccessRequestListResponse(PagedResponse):
    items: list[AccessRequestResponse]


class ScopeResponse(Strict):
    id: uuid.UUID
    kind: ScopeType
    name: str
    parent_id: uuid.UUID | None
    parent_name: str
    created_at: datetime


class ScopeListResponse(PagedResponse):
    items: list[ScopeResponse]

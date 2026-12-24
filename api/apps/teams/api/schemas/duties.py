from __future__ import annotations

import uuid
from datetime import date
from typing import ClassVar

from pydantic import Field

from apps.identity.api.schemas import CursorQuery, Strict
from apps.teams.api.schemas.common import (
    DutyPeriodValue,
    DutyScopeTypeValue,
    DutyTypeValue,
    Patch,
    Record,
    UtcDatetime,
)
from apps.teams.domain.enums import DutyScopeType


class DutyQuery(CursorQuery):
    member_id: uuid.UUID | None = None
    duty: DutyTypeValue | None = None
    scope_type: DutyScopeTypeValue | None = None
    scope_id: uuid.UUID | None = None
    period: DutyPeriodValue | None = None


class DutyCreate(Strict):
    member_id: uuid.UUID
    duty: DutyTypeValue
    scope_type: DutyScopeTypeValue = DutyScopeType.ORGANIZATION
    scope_id: uuid.UUID | None = Field(default=None, description="The registered event or school.")
    from_date: date | None = None
    until_date: date | None = None


class DutyPatch(Patch):
    CLEARABLE: ClassVar[frozenset[str]] = frozenset({"scope_id", "from_date", "until_date"})

    scope_type: DutyScopeTypeValue | None = None
    scope_id: uuid.UUID | None = None
    from_date: date | None = None
    until_date: date | None = None


class DutyHandover(Strict):
    to_member_id: uuid.UUID
    until_date: date = Field(description="The last day of the person handing over. The next one starts a day later.")


class DutyResponse(Record):
    id: uuid.UUID
    member_id: uuid.UUID
    member_name: str
    duty: DutyTypeValue
    scope_type: DutyScopeTypeValue
    scope_id: uuid.UUID | None
    scope_name: str | None
    from_date: date | None
    until_date: date | None
    period: DutyPeriodValue
    handover_to_member_id: uuid.UUID | None
    handover_to_member_name: str | None
    can_manage: bool = Field(description="Whether the caller may change or hand over this duty.")
    version: int
    created_at: UtcDatetime
    updated_at: UtcDatetime


class DutyListResponse(Record):
    items: list[DutyResponse]
    next_cursor: str | None


class DutyHandoverResponse(Record):
    handed_over: DutyResponse
    next_duty: DutyResponse

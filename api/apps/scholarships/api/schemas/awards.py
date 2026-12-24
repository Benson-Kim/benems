from __future__ import annotations

import uuid
from datetime import date
from typing import Any, ClassVar

from pydantic import Field

from apps.identity.api.endpoints import CursorResponse
from apps.identity.api.schemas import CursorQuery, Strict
from apps.scholarships.api.schemas.common import (
    AwardActionValue,
    AwardCommandValue,
    AwardStateValue,
    Conditions,
    HoldKindValue,
    IsoCurrency,
    MoneyMinor,
    Patch,
    ReasonText,
    Record,
    UtcDatetime,
)
from apps.scholarships.domain.rules import AwardTerms


class ScholarshipAwardQuery(CursorQuery):
    state: AwardStateValue | None = None
    application_id: uuid.UUID | None = None


class ScholarshipAwardCreate(Strict):
    application_id: uuid.UUID
    starts_on: date | None = None
    ends_on: date | None = None
    amount_minor: MoneyMinor | None = None
    currency: IsoCurrency | None = None
    conditions: Conditions = ""
    reason: ReasonText

    def terms(self) -> AwardTerms:
        return AwardTerms(
            self.starts_on,
            self.ends_on,
            self.amount_minor,
            self.currency.value if self.currency else "",
            self.conditions,
        )


class ScholarshipAwardPatch(Patch):
    """The amount and its currency are changed, or cleared, together."""

    CLEARABLE: ClassVar[frozenset[str]] = frozenset({"starts_on", "ends_on", "amount_minor", "currency"})

    starts_on: date | None = None
    ends_on: date | None = None
    amount_minor: MoneyMinor | None = None
    currency: IsoCurrency | None = None
    conditions: Conditions | None = None

    def changes(self) -> dict[str, Any]:
        changes = self.sent("starts_on", "ends_on", "amount_minor", "currency", "conditions")
        if "currency" in changes:
            changes["currency"] = self.currency.value if self.currency else ""
        return changes


class ScholarshipAwardTransitionRequest(Strict):
    action: AwardCommandValue
    reason: ReasonText


class ScholarshipAwardReceipt(Record):
    id: uuid.UUID
    application_id: uuid.UUID
    state: AwardStateValue
    version: int


class ScholarshipAwardBrief(Record):
    id: uuid.UUID
    state: AwardStateValue
    version: int


class ScholarshipAwardItem(Record):
    id: uuid.UUID
    application_id: uuid.UUID
    reference_code: str
    graduate_id: uuid.UUID
    graduate_name: str
    course_label: str
    state: AwardStateValue
    hold_kind: HoldKindValue
    activated_at: UtcDatetime | None
    starts_on: date | None
    ends_on: date | None
    amount_minor: int | None
    currency: str
    version: int
    created_at: UtcDatetime


class ScholarshipAwardListResponse(CursorResponse):
    items: list[ScholarshipAwardItem]


class ScholarshipAwardStep(Record):
    sequence: int
    action: AwardActionValue
    from_state: str
    to_state: AwardStateValue
    reason: str
    actor_name: str
    created_at: UtcDatetime


class ScholarshipAwardDetailResponse(ScholarshipAwardItem):
    conditions: str
    history: list[ScholarshipAwardStep] = Field(description="The latest steps, newest first.")

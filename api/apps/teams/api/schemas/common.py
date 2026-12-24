"""Field types and base classes the team schemas share."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, ClassVar

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints, WithJsonSchema, model_validator

from apps.identity.api.schemas import Strict
from apps.teams.domain.enums import (
    DutyPeriod,
    DutyScopeType,
    DutyType,
    TaskChangeKind,
    TaskCommand,
    TaskState,
    TeamMemberStatus,
    TeamVolunteerRole,
)
from apps.teams.domain.rules import MAX_COUNTY, MAX_DESCRIPTION, MAX_NAME, MAX_REASON, MAX_TITLE


def _listed(enum: type[StrEnum]) -> WithJsonSchema:
    """Documents the values in place, so an enum of another module with the same name is never mixed up with it."""
    return WithJsonSchema({"type": "string", "enum": [item.value for item in enum]})


TeamVolunteerRoleValue = Annotated[TeamVolunteerRole, _listed(TeamVolunteerRole)]
TeamMemberStatusValue = Annotated[TeamMemberStatus, _listed(TeamMemberStatus)]
DutyTypeValue = Annotated[DutyType, _listed(DutyType)]
DutyScopeTypeValue = Annotated[DutyScopeType, _listed(DutyScopeType)]
DutyPeriodValue = Annotated[DutyPeriod, _listed(DutyPeriod)]
TaskStateValue = Annotated[TaskState, _listed(TaskState)]
TaskCommandValue = Annotated[TaskCommand, _listed(TaskCommand)]
TaskChangeKindValue = Annotated[TaskChangeKind, _listed(TaskChangeKind)]

UtcDatetime = Annotated[datetime, AfterValidator(lambda value: value.astimezone(UTC))]
MemberName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=MAX_NAME)]
County = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_COUNTY)]
TaskTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TITLE)]
TaskDescription = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_DESCRIPTION)]
OptionalReason = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_REASON)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=MAX_REASON)]
SearchText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class Patch(Strict):
    """A request that changes only the fields it names. ``CLEARABLE`` fields may be sent as null."""

    CLEARABLE: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def _null_only_where_it_means_something(self) -> Patch:
        empty = {name for name in self.model_fields_set if getattr(self, name) is None}
        if empty - self.CLEARABLE:
            raise ValueError(f"These fields cannot be empty: {', '.join(sorted(empty - self.CLEARABLE))}.")
        return self

    def changes(self) -> dict[str, Any]:
        """The fields the request names, with the values it gives them."""
        return {name: getattr(self, name) for name in type(self).model_fields if name in self.model_fields_set}


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

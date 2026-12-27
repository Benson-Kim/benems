"""Field types and base classes the scholarship schemas share."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, ClassVar

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, WithJsonSchema, model_validator

from apps.identity.api.endpoints import Changes
from apps.platform.domain.money import Currency
from apps.scholarships.domain.enums import (
    AmendmentState,
    ApplicationCommand,
    ApplicationSource,
    ApplicationState,
    AssignmentCommand,
    AssignmentState,
    AwardAction,
    AwardCommand,
    AwardState,
    ChecklistStatus,
    ContestState,
    CycleCommand,
    CycleState,
    DatePrecision,
    DecisionOutcome,
    DecisionSource,
    HoldKind,
    OpenQuestion,
    Recommendation,
    ReconsiderationAwardAction,
    RevisionKind,
    RubricStatus,
    ScoreVisibility,
)
from apps.scholarships.domain.facts import FactCategory, FactSource, FactType
from apps.scholarships.domain.rubric import GateOutcome, MissingPolicy, ScoreReason
from apps.scholarships.services.cohorts import Cohort, SchoolBand

MAX_AMOUNT_MINOR = 10**14


def _listed(enum: type[StrEnum], *without: StrEnum) -> WithJsonSchema:
    """Documents the values in place, so an enum of another module with the same name is never mixed up with it."""
    return WithJsonSchema({"type": "string", "enum": [item.value for item in enum if item not in without]})


CycleStateValue = Annotated[CycleState, _listed(CycleState)]
CycleCommandValue = Annotated[CycleCommand, _listed(CycleCommand)]
ApplicationStateValue = Annotated[ApplicationState, _listed(ApplicationState)]
ApplicationCommandValue = Annotated[ApplicationCommand, _listed(ApplicationCommand)]
ApplicationSourceValue = Annotated[ApplicationSource, _listed(ApplicationSource)]
RevisionKindValue = Annotated[RevisionKind, _listed(RevisionKind)]
ChecklistStatusValue = Annotated[ChecklistStatus, _listed(ChecklistStatus)]
AssignmentStateValue = Annotated[AssignmentState, _listed(AssignmentState)]
AssignmentCommandValue = Annotated[AssignmentCommand, _listed(AssignmentCommand)]
RecommendationValue = Annotated[Recommendation, _listed(Recommendation)]
OutcomeValue = Annotated[DecisionOutcome, _listed(DecisionOutcome)]
DecisionSourceValue = Annotated[DecisionSource, _listed(DecisionSource)]
DatePrecisionValue = Annotated[DatePrecision, _listed(DatePrecision)]
AwardStateValue = Annotated[AwardState, _listed(AwardState)]
AwardCommandValue = Annotated[AwardCommand, _listed(AwardCommand)]
AwardActionValue = Annotated[AwardAction, _listed(AwardAction)]
HoldKindValue = Annotated[HoldKind, _listed(HoldKind)]
ReconsiderationAwardActionValue = Annotated[ReconsiderationAwardAction, _listed(ReconsiderationAwardAction)]
RubricStatusValue = Annotated[RubricStatus, _listed(RubricStatus)]
ScoreVisibilityValue = Annotated[ScoreVisibility, _listed(ScoreVisibility)]
AmendmentStateValue = Annotated[AmendmentState, _listed(AmendmentState)]
ContestStateValue = Annotated[ContestState, _listed(ContestState)]
OpenQuestionValue = Annotated[OpenQuestion, _listed(OpenQuestion)]
FactCategoryValue = Annotated[FactCategory, _listed(FactCategory)]
FactSourceValue = Annotated[FactSource, _listed(FactSource)]
FactTypeValue = Annotated[FactType, _listed(FactType)]
GateOutcomeValue = Annotated[GateOutcome, _listed(GateOutcome)]
MissingPolicyValue = Annotated[MissingPolicy, _listed(MissingPolicy)]
ScoreReasonValue = Annotated[ScoreReason, _listed(ScoreReason)]
CohortValue = Annotated[Cohort, _listed(Cohort)]
SchoolBandValue = Annotated[SchoolBand, _listed(SchoolBand)]
IsoCurrency = Annotated[Currency, _listed(Currency)]

UtcDatetime = Annotated[datetime, AfterValidator(lambda value: value.astimezone(UTC))]
CycleLabel = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
CourseLabel = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
ReasonText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=2000)]
Conditions = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
EvidenceRef = Annotated[str, StringConstraints(strip_whitespace=True, max_length=128)]
ChecklistKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,47}$")]
MoneyMinor = Annotated[int, Field(gt=0, le=MAX_AMOUNT_MINOR, strict=True)]
Version = Annotated[int, Field(ge=1, strict=True)]


class Patch(Changes):
    """A partial update whose ``CLEARABLE`` fields may be sent as null."""

    CLEARABLE: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def _null_only_where_it_means_something(self) -> Patch:
        empty = {name for name in self.model_fields_set if getattr(self, name) is None}
        if empty - self.CLEARABLE:
            raise ValueError(f"These fields cannot be empty: {', '.join(sorted(empty - self.CLEARABLE))}.")
        return self


class Record(BaseModel):
    """A response, read from the attributes of what a service returned."""

    model_config = ConfigDict(extra="forbid", frozen=True, from_attributes=True)

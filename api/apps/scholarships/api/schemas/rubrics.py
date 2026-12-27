"""The rules of a cycle, changes proposed to them, and what they lead to. Counts are null where they would be told
about fewer than five people."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Any

from pydantic import Field, StringConstraints

from apps.identity.api.schemas import Strict
from apps.platform.services.paging import MAX_OFFSET, MAX_PAGE_SIZE
from apps.scholarships.api.schemas.common import (
    AmendmentStateValue,
    CohortValue,
    FactCategoryValue,
    FactSourceValue,
    FactTypeValue,
    GateOutcomeValue,
    LongText,
    MissingPolicyValue,
    Record,
    RubricStatusValue,
    SchoolBandValue,
    ScoreReasonValue,
    ScoreVisibilityValue,
    UtcDatetime,
    Version,
)
from apps.scholarships.domain.facts import MAX_CODED_LENGTH
from apps.scholarships.domain.rubric import MAX_PARAMETERS

AssessmentReference = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9/_.-]{2,63}$")
]
Gates = Annotated[dict[str, Any], Field(description="Conditions joined by and, or and not, up to six levels deep.")]
Parameters = Annotated[
    list[dict[str, Any]],
    Field(
        min_length=1,
        max_length=MAX_PARAMETERS,
        description="What earns points. The weights are whole basis points that add up to exactly 10000.",
    ),
]


class ScholarshipRules(Strict):
    gates: Gates
    parameters: Parameters


class ScholarshipRubricWrite(ScholarshipRules):
    dpia_reference_code: AssessmentReference | None = Field(
        default=None, description="The data protection assessment that covers these rules. Needed to open the cycle."
    )


class ScholarshipRubricReceipt(Record):
    id: uuid.UUID
    cycle_id: uuid.UUID
    version_number: int
    status: RubricStatusValue
    rules_sha256: str
    version: int


class ScholarshipRubricItem(ScholarshipRubricReceipt):
    gates: dict[str, Any]
    parameters: list[dict[str, Any]]
    dpia_reference_code: str
    is_mine: bool = Field(description="Whether the caller wrote any of these rules, and so may not open with them.")
    can_open: bool
    created_at: UtcDatetime
    updated_at: UtcDatetime
    frozen_at: UtcDatetime | None


class ScholarshipFact(Record):
    key: str
    label: str
    type: FactTypeValue
    category: FactCategoryValue
    source: FactSourceValue
    allowed: list[str]
    minimum: int
    maximum: int
    is_attestable: bool


class ScholarshipRubricListResponse(Record):
    items: list[ScholarshipRubricItem]
    facts: list[ScholarshipFact] = Field(description="Every fact a rule may ask about.")
    can_manage: bool
    has_conflict: bool = Field(description="Whether the caller has a conflict of interest in this cycle.")


class ScholarshipCycleOpen(Strict):
    rubric_id: uuid.UUID
    rubric_version: Version = Field(description="The version of the draft that was read before opening with it.")


class ScholarshipPreviewBand(Record):
    band: SchoolBandValue
    people: int | None
    eligible: int | None
    needs_verification: int | None
    ineligible: int | None
    scores: list[int | None] = Field(description="People in each fifth of the scale, lowest first.")


class ScholarshipRubricPreview(Record):
    cohort: CohortValue
    people: int | None
    bands: list[ScholarshipPreviewBand]
    is_partial: bool = Field(description="The group is larger than one preview reads.")


class ScholarshipAmendmentCreate(ScholarshipRules):
    board_justification: LongText
    dpia_reference_code: AssessmentReference


class ScholarshipAmendmentReceipt(Record):
    id: uuid.UUID
    cycle_id: uuid.UUID
    state: AmendmentStateValue
    version: int


class ScholarshipAmendmentImpact(Record):
    evaluated: int | None
    newly_eligible: int | None
    no_longer_eligible: int | None
    score_raised: int | None
    score_lowered: int | None


class ScholarshipAmendmentItem(ScholarshipAmendmentReceipt):
    base_version_number: int
    gates: dict[str, Any]
    parameters: list[dict[str, Any]]
    board_justification: str
    dpia_reference_code: str
    impact: ScholarshipAmendmentImpact
    proposed_by_name: str
    proposed_at: UtcDatetime
    approved_by_name: str
    approved_at: UtcDatetime | None
    can_approve: bool


class ScholarshipAmendmentListResponse(Record):
    items: list[ScholarshipAmendmentItem]
    can_manage: bool
    has_conflict: bool = Field(description="Amendments are closed to someone with a conflict in the cycle.")


class ScholarshipShortlistQuery(Strict):
    offset: int = Field(default=0, ge=0, le=MAX_OFFSET)
    limit: int = Field(default=50, ge=1, le=MAX_PAGE_SIZE)


class ScholarshipParameterScore(Record):
    param_id: str
    points_bps: int
    weight_bps: int
    missing_policy_applied: MissingPolicyValue | None
    reason_code: ScoreReasonValue


class ScholarshipShortlistItem(Record):
    application_id: uuid.UUID
    reference_code: str
    graduate_name: str
    outcome: GateOutcomeValue
    details_removed: bool = Field(
        description="The applicant's personal data was erased, and with it the reasons and each criterion's points."
    )
    reason_codes: list[str]
    total_score_bps: int
    verified_parameter_count: int
    parameter_scores: list[ScholarshipParameterScore]
    rank: int | None
    submitted_at: UtcDatetime
    evaluated_at: UtcDatetime


class ScholarshipShortlistResponse(Record):
    items: list[ScholarshipShortlistItem]
    next_offset: int | None
    ranks_shown: bool = Field(description="Ranks are given only to someone who may see every application ranked.")
    score_visibility_policy: ScoreVisibilityValue
    awaiting_my_review: int = Field(description="Applications whose scores open once the caller has recommended.")


class ScholarshipAttestationCreate(Strict):
    fact_key: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    value: (
        Annotated[bool, Field(strict=True)]
        | Annotated[int, Field(strict=True)]
        | Annotated[str, StringConstraints(min_length=1, max_length=MAX_CODED_LENGTH)]
    )
    effective_on: date
    evidence_note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""
    source_ref: Annotated[str, StringConstraints(strip_whitespace=True, max_length=128)] = ""
    survey_submission_id: uuid.UUID | None = Field(
        default=None, description="The answers this rests on. Required for a fact the graduate gave in a survey."
    )


class ScholarshipAttestationReceipt(Record):
    id: uuid.UUID
    beneficiary_id: uuid.UUID
    fact_key: str
    effective_on: date
    attested_at: UtcDatetime

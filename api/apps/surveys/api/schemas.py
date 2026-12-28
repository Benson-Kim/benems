from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Self

from pydantic import AfterValidator, Field, model_validator

from apps.identity.api.endpoints import Changes, CursorResponse, text
from apps.identity.api.schemas import CursorQuery, Strict
from apps.identity.domain.roles import ScopeType
from apps.surveys.domain.definition import Definition
from apps.surveys.domain.enums import CampaignMode, CampaignStatus, SurveyAssignmentStatus, VersionStatus
from apps.surveys.domain.limits import MAX_AUDIENCE, MAX_QUESTIONS_PER_VERSION, MIN_ANONYMOUS_GROUP
from apps.surveys.domain.questions import Answer
from apps.surveys.domain.soundness import ProblemCode
from apps.surveys.models import MAX_CODE, MAX_NOTE, MAX_TITLE
from apps.surveys.services.context import Scope
from apps.surveys.services.definitions import AnyQuestion

UtcDatetime = Annotated[datetime, AfterValidator(lambda value: value.astimezone(UTC))]
Title = Annotated[str, text(MAX_TITLE, required=True)]
Code = Annotated[str, text(MAX_CODE, required=True)]
SmallestGroup = Annotated[
    int, Field(ge=1, le=1000, strict=True, description="Fewest people any figure given out may stand for.")
]


class ScopeFields(Strict):
    """Where a new record belongs: the whole organization, or one registered scope."""

    scope_type: ScopeType = ScopeType.ORGANIZATION
    scope_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _scope_is_whole(self) -> Self:
        if (self.scope_type is ScopeType.ORGANIZATION) != (self.scope_id is None):
            raise ValueError("Every scope except the organization needs its id.")
        return self

    @property
    def scope(self) -> Scope:
        return Scope(self.scope_type, self.scope_id)


class ScopedResponse(Strict):
    scope_type: ScopeType
    scope_id: uuid.UUID | None


# --- Question bank ----------------------------------------------------------------------------------


class QuestionBankQuery(CursorQuery):
    kind: str | None = Field(default=None, min_length=1, max_length=32)
    archived: bool = False


class QuestionBankCreate(ScopeFields):
    name: Title
    question: AnyQuestion


class QuestionBankRename(Strict):
    name: Title


class QuestionBankReword(Strict):
    question: AnyQuestion


class QuestionBankItemResponse(ScopedResponse):
    id: uuid.UUID
    version: int
    name: str
    kind: str
    latest_number: int
    latest_version_id: uuid.UUID = Field(description="Sent as bank_version_id when the question is put in a survey.")
    question: AnyQuestion
    archived_at: UtcDatetime | None
    archive_reason: str
    updated_at: UtcDatetime


class QuestionBankPage(CursorResponse):
    items: list[QuestionBankItemResponse]


class QuestionBankVersionResponse(Strict):
    id: uuid.UUID
    number: int
    question: AnyQuestion
    created_at: UtcDatetime


class QuestionBankVersionPage(CursorResponse):
    items: list[QuestionBankVersionResponse]


# --- Instruments ------------------------------------------------------------------------------------


class SurveyInstrumentCreate(ScopeFields):
    code: Code
    definition: Definition


class SurveyInstrumentClone(ScopeFields):
    code: Code
    version_id: uuid.UUID


class SurveyDefinitionBody(Strict):
    definition: Definition


class SurveyProblem(Strict):
    code: ProblemCode
    question_id: str
    message: str


class SurveyDefinitionCheck(Strict):
    """Whether a definition could be published as it stands."""

    problems: list[SurveyProblem]


class SurveyFigure(Strict):
    key: str = Field(description="What a survey's text writes in single braces.")
    label: str
    words: str = Field(description="The number now, or a limit such as “fewer than 5” when it stands for a few people.")


class SurveyFigureList(Strict):
    items: list[SurveyFigure]


class SurveyVersionSummary(Strict):
    id: uuid.UUID
    template_version: int
    status: VersionStatus
    title: str
    question_count: int
    created_at: UtcDatetime
    published_at: UtcDatetime | None
    retired_at: UtcDatetime | None


class SurveyVersionResponse(SurveyVersionSummary):
    instrument_id: uuid.UUID
    definition: Definition


class SurveyInstrumentResponse(ScopedResponse):
    id: uuid.UUID
    version: int
    code: str
    title: str
    versions: list[SurveyVersionSummary] = Field(description="Newest first.")
    updated_at: UtcDatetime


class SurveyInstrumentPage(CursorResponse):
    items: list[SurveyInstrumentResponse]


# --- Campaigns --------------------------------------------------------------------------------------


class SurveyCampaignQuery(CursorQuery):
    status: CampaignStatus | None = None


class SurveyCampaignCreate(ScopeFields):
    instrument_id: uuid.UUID
    template_version: int = Field(ge=1, le=2_000_000_000, strict=True)
    title: Title
    mode: CampaignMode = Field(
        description=(
            "An anonymous campaign belongs to a school or to the whole organization, and its survey asks for no files "
            "and no answers in people's own words."
        )
    )
    min_k_anonymity: SmallestGroup = MIN_ANONYMOUS_GROUP
    closes_on: date = Field(description="The last day answers are taken.")


class SurveyCampaignPatch(Changes):
    title: Title | None = None
    mode: CampaignMode | None = None
    min_k_anonymity: SmallestGroup | None = None
    closes_on: date | None = None

    @model_validator(mode="after")
    def _nothing_is_cleared(self) -> Self:
        empty = sorted(name for name in self.model_fields_set if getattr(self, name) is None)
        if empty:
            raise ValueError(f"These fields cannot be empty: {', '.join(empty)}.")
        return self


class SurveyCampaignOpen(Strict):
    beneficiary_ids: Annotated[list[uuid.UUID], Field(min_length=1, max_length=MAX_AUDIENCE)] | None = Field(
        default=None,
        description=(
            "Whom to send it to. Left out, every graduate of its school or of the organization, which is the only "
            "choice for an anonymous campaign."
        ),
    )


class SurveyCampaignResponse(ScopedResponse):
    id: uuid.UUID
    version: int
    title: str
    instrument_id: uuid.UUID
    instrument_code: str
    template_version: int
    mode: CampaignMode
    status: CampaignStatus
    min_k_anonymity: int
    opens_at: UtcDatetime | None
    closes_on: date
    closed_at: UtcDatetime | None
    eligible_count: int
    submitted_count: str = Field(description="A range such as 5-9 while an anonymous campaign is open, else exact.")
    created_at: UtcDatetime
    updated_at: UtcDatetime


class SurveyCampaignPage(CursorResponse):
    items: list[SurveyCampaignResponse]


class SurveyAudience(Strict):
    eligible_count: int


_LEFT_OUT = "Null when it could tell what a few people answered or, in an anonymous campaign, what everybody did."


class SurveyResultCell(Strict):
    option_id: str
    label: str
    row_id: str
    row_label: str
    count: int | None = Field(description=_LEFT_OUT)


class SurveyQuestionResult(Strict):
    question_id: str
    label: str
    kind: str
    answered: int | None = Field(description=_LEFT_OUT)
    has_mean: bool = Field(description="Whether there is an average, which may be left out.")
    mean: str | None = Field(description="Null when there is none or it is left out.")
    cells: list[SurveyResultCell]


class SurveyResults(Strict):
    campaign_id: uuid.UUID
    submitted_count: int
    min_k_anonymity: int
    questions: list[SurveyQuestionResult]


# --- Answers sent under a name ----------------------------------------------------------------------


class SurveyAnswerSetSummary(Strict):
    id: uuid.UUID
    campaign_id: uuid.UUID
    beneficiary_id: uuid.UUID
    kh_code: str
    full_name: str
    submitted_at: UtcDatetime


class SurveyAnswerSetPage(CursorResponse):
    items: list[SurveyAnswerSetSummary]


class SurveyAnswerFile(Strict):
    question_id: str
    document_id: uuid.UUID
    file_name: str | None = Field(description="Empty for someone who may read the answers but not open the file.")


class SurveyAnswerSetResponse(SurveyAnswerSetSummary):
    definition: Definition
    answers: dict[str, Answer]
    files: list[SurveyAnswerFile]


class SurveyRemarkCreate(Strict):
    body: Annotated[str, text(MAX_NOTE, required=True)]


class SurveyRemarkResponse(Strict):
    id: uuid.UUID
    body: str
    author_id: uuid.UUID
    created_at: UtcDatetime


class SurveyRemarkPage(CursorResponse):
    items: list[SurveyRemarkResponse]


# --- The respondent's portal ------------------------------------------------------------------------


class PortalSurveyAnswers(Strict):
    answers: Annotated[dict[str, Answer], Field(max_length=MAX_QUESTIONS_PER_VERSION)]


class PortalSurveySummary(Strict):
    id: uuid.UUID
    version: int
    title: str
    mode: CampaignMode
    status: SurveyAssignmentStatus
    takes_answers: bool
    closes_on: date
    completed_on: date | None = Field(description="Never set for an anonymous survey.")


class PortalSurveyPage(CursorResponse):
    items: list[PortalSurveySummary]


class PortalSurveyResponse(PortalSurveySummary):
    today: date = Field(description="The server's date, which date questions are checked against.")
    definition: Definition
    answers: dict[str, Answer] = Field(description="What was entered so far. Empty once sent.")

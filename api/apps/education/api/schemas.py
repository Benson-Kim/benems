from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, model_validator

from apps.beneficiaries.domain.values import ObservationAudience, ObservationTone
from apps.education.domain.instruments import MAX_ANSWER
from apps.education.models import (
    ACADEMIC_YEAR,
    MAX_NOTE,
    AcademicPeriod,
    SurveyStatus,
    TranscriptStatus,
)
from apps.identity.api.endpoints import Changes, CursorResponse, optional, text
from apps.identity.api.schemas import CursorQuery, Strict

MAX_FILE_SIZE = 20 * 1024 * 1024
FileType = Literal["application/pdf", "image/jpeg", "image/png", "image/webp"]
Short = Annotated[str, text(64)]
NoteText = Annotated[str, text(MAX_NOTE, required=True)]
Reason = Annotated[str, text(500, required=True)]
FileName = Annotated[str, text(160, required=True, pattern=r"^[^/\\]+$")]


class TermResultsBody(Strict):
    level: Annotated[str, text(32, required=True)]
    recorded_on: date | None = None
    subjects_recorded: int = Field(default=0, ge=0, le=100)
    average_grade: Annotated[str, text(16)] = ""
    grade_label: Annotated[str, text(32)] = ""
    grade_points: Decimal | None = Field(default=None, ge=0, le=999, decimal_places=2)
    position: int | None = Field(default=None, ge=1, le=100_000)
    total_in_class: int | None = Field(default=None, ge=1, le=100_000)
    notes: Annotated[str, text(MAX_NOTE)] = ""


class AcademicRecordCreate(TermResultsBody):
    academic_year: Annotated[str, text(16, required=True, pattern=ACADEMIC_YEAR)]
    term: AcademicPeriod


class AcademicRecordCorrection(TermResultsBody):
    """The full corrected results. Anything left out is recorded as empty, not carried over."""

    reason: Reason


class Withdrawal(Strict):
    reason: Reason


class AcademicRecordResponse(Strict):
    id: uuid.UUID
    version: int
    beneficiary_id: uuid.UUID
    supersedes_id: uuid.UUID | None
    academic_year: str
    term: str
    level: str
    recorded_on: date
    subjects_recorded: int
    average_grade: str
    grade_label: str
    grade_points: Decimal | None
    position: int | None
    total_in_class: int | None
    notes: str
    is_withdrawn: bool
    change_reason: str
    recorded_by_id: uuid.UUID
    recorded_by_name: str
    created_at: datetime


class AcademicRecordPage(CursorResponse):
    items: list[AcademicRecordResponse]


class Enrolment(Strict):
    institution: Annotated[str, text(120, required=True)]
    programme: Annotated[str, text(120)] = ""
    level: Short = ""
    start_year: int | None = Field(default=None, ge=1980, le=2100)
    end_year: int | None = Field(default=None, ge=1980, le=2100)
    status: Short = ""

    @model_validator(mode="after")
    def _ends_after_it_starts(self) -> Enrolment:
        if self.start_year and self.end_year and self.end_year < self.start_year:
            raise ValueError("The end year cannot be before the start year.")
        return self


class GraduateProfileCreate(Strict):
    kcse_year: int | None = Field(default=None, ge=1980, le=2100)
    enrolments: list[Enrolment] = Field(default_factory=list, max_length=20)
    follow_up_reason: Annotated[str, text(500)] = ""
    follow_up_owner_id: uuid.UUID | None = None


class GraduateProfileUpdate(Changes):
    kcse_year: Annotated[int, Field(ge=1980, le=2100)] | None = optional()
    enrolments: Annotated[list[Enrolment], Field(max_length=20)] = optional()
    follow_up_reason: Annotated[str, text(500)] = optional()
    follow_up_owner_id: uuid.UUID | None = optional()


class GraduateProfileResponse(Strict):
    id: uuid.UUID
    version: int
    beneficiary_id: uuid.UUID
    kcse_year: int | None
    enrolments: list[Enrolment]
    follow_up_reason: str
    follow_up_owner_id: uuid.UUID | None
    updated_at: datetime


class ObservationCreate(Strict):
    tone: ObservationTone
    title: Annotated[str, text(150, required=True)]
    audience: ObservationAudience = ObservationAudience.STAFF
    description: Annotated[str, text(MAX_NOTE)] = ""
    category: Short = ""
    subject: Short = ""
    observed_on: date | None = None
    academic_record_id: uuid.UUID | None = None


class ObservationResponse(Strict):
    id: uuid.UUID
    version: int
    beneficiary_id: uuid.UUID
    academic_record_id: uuid.UUID | None
    academic_year: str | None
    term: str | None
    tone: ObservationTone
    title: str
    description: str
    category: str
    subject: str
    audience: ObservationAudience
    observed_on: date
    author_id: uuid.UUID
    author_name: str
    archived_at: datetime | None
    created_at: datetime


class ObservationPage(CursorResponse):
    items: list[ObservationResponse]


class QuestionResponse(Strict):
    id: str
    text: str
    kind: Literal["scale", "text"]


class InstrumentResponse(Strict):
    id: str
    version: int
    title: str
    questions: list[QuestionResponse]


class InstrumentList(Strict):
    items: list[InstrumentResponse]


class SurveyQuery(CursorQuery):
    beneficiary_id: uuid.UUID | None = None
    status: SurveyStatus | None = None


class SurveyAssign(Strict):
    beneficiary_id: uuid.UUID
    instrument_id: Annotated[str, text(32, required=True)]
    due_on: date | None = None


class SurveyAnswers(Strict):
    answers: dict[Annotated[str, text(32, required=True)], Annotated[str, text(MAX_ANSWER, required=True)]] = Field(
        max_length=50, description="One answer for each question id of the survey."
    )


class OwnSurveyResponse(Strict):
    """A survey as the graduate sees it. Staff remarks are never part of it."""

    id: uuid.UUID
    version: int
    instrument_id: str
    instrument_version: int
    title: str
    questions: list[QuestionResponse]
    status: SurveyStatus
    assigned_on: date
    due_on: date | None
    answers: dict[str, str]
    submitted_at: datetime | None


class OwnSurveyPage(CursorResponse):
    items: list[OwnSurveyResponse]


class SurveyResponse(OwnSurveyResponse):
    beneficiary_id: uuid.UUID
    assigned_by_id: uuid.UUID


class SurveyPage(CursorResponse):
    items: list[SurveyResponse]


class StaffNoteCreate(Strict):
    body: NoteText


class StaffNoteResponse(Strict):
    id: uuid.UUID
    body: str
    author_id: uuid.UUID
    author_name: str
    created_at: datetime


class StaffNotePage(CursorResponse):
    items: list[StaffNoteResponse]


class TranscriptQuery(CursorQuery):
    beneficiary_id: uuid.UUID | None = None
    status: TranscriptStatus | None = None


class FileDetails(Strict):
    name: FileName
    size: int = Field(ge=1, le=MAX_FILE_SIZE)
    content_type: FileType


class TranscriptSubmit(Strict):
    institution: Annotated[str, text(120, required=True)]
    year: int = Field(ge=2000, le=2100)
    period: AcademicPeriod
    document_id: uuid.UUID | None = Field(default=None, description="A finished upload of yours.")
    file: FileDetails | None = Field(
        default=None, description="The file's details, accepted only while developing without document storage."
    )

    @model_validator(mode="after")
    def _names_one_file(self) -> TranscriptSubmit:
        if (self.document_id is None) == (self.file is None):
            raise ValueError("Send either document_id or file.")
        return self


class ReturnToGraduate(Strict):
    reason: Reason = Field(description="The graduate reads this.")


class OwnTranscriptResponse(Strict):
    """A transcript as the graduate sees it. Staff remarks are never part of it."""

    id: uuid.UUID
    version: int
    institution: str
    year: int
    period: AcademicPeriod
    file_name: str
    file_size: int
    file_type: str
    document_id: uuid.UUID | None
    uploaded_on: date
    status: TranscriptStatus
    return_reason: str


class OwnTranscriptPage(CursorResponse):
    items: list[OwnTranscriptResponse]


class TranscriptResponse(OwnTranscriptResponse):
    beneficiary_id: uuid.UUID
    reviewed_by_id: uuid.UUID | None


class TranscriptPage(CursorResponse):
    items: list[TranscriptResponse]

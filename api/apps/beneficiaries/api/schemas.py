from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import Field

from apps.beneficiaries.domain.majority import (
    EARLIEST_BIRTH_YEAR,
    LATEST_BIRTH_YEAR,
    ConsentAction,
    ConsentPurpose,
    MajorityStatus,
)
from apps.beneficiaries.domain.values import BeneficiaryStage, BeneficiaryStatus, NoteAudience
from apps.beneficiaries.models import MAX_NOTE, MergeRequestStatus
from apps.identity.api.endpoints import Changes, CursorResponse, Name, Search, optional, text
from apps.identity.api.schemas import CursorQuery, Email, Strict

Short = Annotated[str, text(64)]
Level = Annotated[str, text(32)]
Phone = Annotated[str, text(32, pattern=r"^[0-9+() .\-/]*$")]
Contact = Annotated[str, text(254, pattern=r"^([^@\s]+@[^@\s]+)?$")]
LongText = Annotated[str, text(MAX_NOTE)]
RequiredText = Annotated[str, text(MAX_NOTE, required=True)]
Explanation = Annotated[str, text(1000)]
RequiredExplanation = Annotated[str, text(1000, required=True)]

BirthYear = Annotated[int, Field(ge=EARLIEST_BIRTH_YEAR, le=LATEST_BIRTH_YEAR)]


class BeneficiaryCreate(Strict):
    school_id: uuid.UUID
    full_name: Name
    stage: BeneficiaryStage
    status: BeneficiaryStatus = BeneficiaryStatus.ACTIVE
    kh_code: Annotated[str, text(32)] = Field(default="", description="Leave empty to be given the next code.")
    level: Level = ""
    county: Short = ""
    case_owner: Annotated[str, text(150)] = ""
    last_contact_on: date | None = None
    date_of_birth: date | None = None
    birth_year: BirthYear | None = Field(default=None, description="For someone whose exact date is not known.")


class BeneficiaryUpdate(Changes):
    school_id: uuid.UUID = optional()
    full_name: Name = optional()
    stage: BeneficiaryStage = optional()
    level: Level = optional()
    county: Short = optional()
    case_owner: Annotated[str, text(150)] = optional()
    last_contact_on: date | None = optional()
    date_of_birth: date | None = optional()
    birth_year: BirthYear | None = optional()


class BeneficiaryQuery(CursorQuery):
    search: Search = ""
    school_id: uuid.UUID | None = None
    status: BeneficiaryStatus | None = None
    stage: BeneficiaryStage | None = None
    archived: bool = False


class BeneficiaryResponse(Strict):
    id: uuid.UUID
    version: int
    kh_code: str
    full_name: str
    stage: BeneficiaryStage
    status: BeneficiaryStatus
    level: str
    county: str
    case_owner: str
    last_contact_on: date | None
    birth_details: Literal["missing", "recorded", "verified"] = Field(
        description="The date itself is shown only to the people who confirm someone's age."
    )
    school_id: uuid.UUID
    school_name: str
    user_id: uuid.UUID | None
    merged_into_id: uuid.UUID | None
    archived_at: datetime | None
    archive_reason: str
    created_at: datetime
    updated_at: datetime


class BeneficiaryPage(CursorResponse):
    items: list[BeneficiaryResponse]


class OwnBeneficiaryResponse(Strict):
    """What a graduate sees of their own record. It leaves out what staff keep for themselves."""

    id: uuid.UUID
    kh_code: str
    full_name: str
    stage: BeneficiaryStage
    level: str
    county: str
    school_name: str


class AccountLink(Strict):
    user_id: uuid.UUID


class StatusChange(Strict):
    status: BeneficiaryStatus
    effective_on: date | None = Field(default=None, description="Today when left out; never in the future.")
    note: Explanation = ""


class StatusEntry(Strict):
    id: uuid.UUID
    from_status: BeneficiaryStatus | None
    to_status: BeneficiaryStatus
    effective_on: date
    note: str
    changed_by_id: uuid.UUID
    changed_by_name: str
    created_at: datetime


class StatusPage(CursorResponse):
    items: list[StatusEntry]


class FamilyMemberCreate(Strict):
    full_name: Name
    relationship: Annotated[str, text(64, required=True)]
    is_guardian: bool = False
    phone: Phone = ""
    email: Contact = ""
    occupation: Annotated[str, text(128)] = ""
    date_of_birth: date | None = None
    gender: Annotated[str, text(32)] = ""
    marital_status: Annotated[str, text(32)] = ""
    employment_status: Short = ""
    education_level: Short = ""
    monthly_income: Short = ""
    id_number: Annotated[str, text(32)] = ""
    notes: LongText = ""


class FamilyMemberUpdate(Changes):
    full_name: Name = optional()
    relationship: Annotated[str, text(64, required=True)] = optional()
    is_guardian: bool = optional()
    phone: Phone = optional()
    email: Contact = optional()
    occupation: Annotated[str, text(128)] = optional()
    date_of_birth: date | None = optional()
    gender: Annotated[str, text(32)] = optional()
    marital_status: Annotated[str, text(32)] = optional()
    employment_status: Short = optional()
    education_level: Short = optional()
    monthly_income: Short = optional()
    id_number: Annotated[str, text(32)] = optional()
    notes: LongText = optional()


class ArchivedQuery(CursorQuery):
    archived: bool = False


class FamilyMemberResponse(Strict):
    id: uuid.UUID
    version: int
    beneficiary_id: uuid.UUID
    full_name: str
    relationship: str
    is_guardian: bool
    is_primary_contact: bool
    phone: str
    email: str
    occupation: str
    date_of_birth: date | None
    gender: str
    marital_status: str
    employment_status: str
    education_level: str
    monthly_income: str
    id_number: str
    notes: str
    archived_at: datetime | None
    archive_reason: str
    created_at: datetime
    updated_at: datetime


class FamilyMemberPage(CursorResponse):
    items: list[FamilyMemberResponse]


class FamilyNoteCreate(Strict):
    body: RequiredText
    audience: NoteAudience = NoteAudience.ALL_STAFF
    category: Short = ""
    noted_on: date | None = None
    member_id: uuid.UUID | None = None


class FamilyNoteResponse(Strict):
    id: uuid.UUID
    version: int
    beneficiary_id: uuid.UUID
    member_id: uuid.UUID | None
    body: str
    audience: NoteAudience
    category: str
    noted_on: date
    author_id: uuid.UUID
    author_name: str
    archived_at: datetime | None
    created_at: datetime


class FamilyNotePage(CursorResponse):
    items: list[FamilyNoteResponse]


class MergeRequestCreate(Strict):
    target_id: uuid.UUID = Field(description="The record to keep. The one in the path is the duplicate.")
    source_version: int = Field(ge=1)
    target_version: int = Field(ge=1)
    reason: RequiredExplanation


class MergeApproval(Strict):
    note: Explanation = ""


class MergeRejection(Strict):
    note: RequiredExplanation


class MergeQuery(CursorQuery):
    status: MergeRequestStatus | None = None


class MergeParty(Strict):
    id: uuid.UUID
    kh_code: str
    full_name: str
    version: int
    has_account: bool = Field(description="A graduate's account is linked. A merge moves it to the target.")


class MergeRequestResponse(Strict):
    id: uuid.UUID
    status: MergeRequestStatus
    source: MergeParty
    target: MergeParty
    source_version: int
    target_version: int
    is_stale: bool = Field(description="A record changed since the request, so it can no longer be approved.")
    reason: str
    requested_by_id: uuid.UUID
    requested_by_name: str = Field(description="Empty for a reader who may not ask for a merge.")
    decided_by_id: uuid.UUID | None
    decision_note: str
    created_at: datetime
    decided_at: datetime | None


class MergeRequestPage(CursorResponse):
    items: list[MergeRequestResponse]


class MajorityQuery(CursorQuery):
    status: MajorityStatus | None = None


class MajorityCaseResponse(Strict):
    id: uuid.UUID
    version: int
    beneficiary_id: uuid.UUID
    kh_code: str
    full_name: str
    school_name: str
    stage: BeneficiaryStage
    status: MajorityStatus
    date_of_birth: date | None
    birth_year: int | None
    verified_by_id: uuid.UUID | None
    verified_at: datetime | None
    verification_note: str
    evidence_document_ref: str
    decision_note: str
    invitation_expires_at: datetime | None
    has_account: bool = Field(description="An account is linked, so opening the portal needs no invitation.")
    completed_at: datetime | None
    guardian_grants_sunset: int = Field(description="How many guardians lost their access when consent was given.")
    created_at: datetime
    updated_at: datetime


class MajorityCasePage(CursorResponse):
    items: list[MajorityCaseResponse]


class MajorityVerify(Strict):
    evidence_document_ref: Annotated[str, text(200, required=True)] = Field(
        description="Where the document is kept, such as a file number. Never its contents."
    )
    date_of_birth: date | None = None
    birth_year: BirthYear | None = Field(default=None, description="When the document shows no exact date.")
    note: LongText = ""


class MajorityInvite(Strict):
    email: Email | None = Field(
        default=None,
        description="Where the invitation goes. Leave it out for someone whose account is already linked: that account "
        "is asked for consent instead.",
    )
    reason: RequiredExplanation


class ConsentQuestion(Strict):
    purpose: ConsentPurpose
    required: bool = Field(description="The portal cannot open without agreeing to this.")


class AdultConsentResponse(Strict):
    id: uuid.UUID | None = Field(description="The case your answers belong to; empty when nobody asked you.")
    status: Literal["not_asked", "waiting", "given"]
    policy_version: str
    questions: list[ConsentQuestion]
    completed_at: datetime | None


class ConsentAnswer(Strict):
    purpose: ConsentPurpose
    action: Literal[ConsentAction.GRANTED, ConsentAction.DECLINED]


class AdultConsentCreate(Strict):
    policy_version: Annotated[str, text(32, required=True)] = Field(description="The wording that was shown.")
    answers: list[ConsentAnswer] = Field(min_length=1, max_length=len(ConsentPurpose))
    note: LongText = ""

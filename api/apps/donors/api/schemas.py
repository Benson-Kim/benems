from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import StrEnum
from typing import Annotated

from pydantic import AwareDatetime, Field

from apps.beneficiaries.domain.sponsorship import ShareField, SponsorshipConsentAction
from apps.donors.domain.values import PartnerKind, ProgrammeKind, SnapshotStatus
from apps.donors.models import MAX_MINOR, MAX_NAME, MAX_TEXT, MAX_TITLE
from apps.identity.api.endpoints import Changes, CursorResponse, optional, text
from apps.identity.api.schemas import Email, Strict
from apps.platform.domain.money import Currency
from apps.publications.api.schemas import Figure, FigureTable, PublicFigures

Name = Annotated[str, text(MAX_NAME, required=True)]
Title = Annotated[str, text(MAX_TITLE, required=True)]
Text = Annotated[str, text(MAX_TEXT)]
RequiredText = Annotated[str, text(MAX_TEXT, required=True)]
Phone = Annotated[str, text(32, pattern=r"^\+?[0-9 ().-]*$")]
Country = Annotated[str, text(2, pattern=r"^([A-Z]{2})?$")]
Address = Annotated[str, text(500)]
Fields = Annotated[list[ShareField], Field(min_length=1, max_length=len(ShareField))]


class DonorCreate(Strict):
    display_name: Name
    partner_kind: PartnerKind
    contact_email: Email | None = None
    phone: Phone = ""
    country_code: Country = Field(default="", description="Two capital letters, such as KE.")
    billing_address: Address = ""
    notes: Text = Field(default="", description="For staff only. The donor never sees it.")


class DonorUpdate(Changes):
    display_name: Name = optional()
    partner_kind: PartnerKind = optional()
    contact_email: Email | None = optional()
    phone: Phone = optional()
    country_code: Country = optional()
    billing_address: Address = optional()
    notes: Text = optional()


class DonorResponse(Strict):
    id: uuid.UUID
    version: int
    partner_code: str = Field(description="Never changes, and outlasts the donor's name in the accounts.")
    display_name: str
    partner_kind: PartnerKind
    contact_email: str
    phone: str
    country_code: str
    billing_address: str
    notes: str
    allow_named_sponsorship: bool
    sponsorship_policy_id: uuid.UUID | None
    archived_at: datetime | None
    archive_reason: str
    created_at: datetime
    updated_at: datetime


class DonorPage(CursorResponse):
    items: list[DonorResponse]


class NamedSponsorshipUpdate(Strict):
    policy_id: uuid.UUID | None = Field(description="An approved policy, or null to stop named sponsorship.")


class FundedProgrammeCreate(Strict):
    programme_kind: ProgrammeKind
    programme_id: uuid.UUID
    programme_public_title: Title = Field(description="What the donor sees. It never names a person.")
    currency: Currency
    committed_minor: int = Field(gt=0, le=MAX_MINOR, description="In cents.")
    active_from: date
    active_until: date | None = None


class FundingEnd(Strict):
    active_until: date


class MilestoneCreate(Strict):
    title: Title = Field(description="What the donor sees. It never names or describes a person.")
    summary: Text = ""
    due_on: date | None = None
    reached_on: date | None = None


class MilestoneReached(Strict):
    reached_on: date


class MilestoneResponse(Strict):
    id: uuid.UUID
    title: str
    summary: str
    due_on: date | None
    reached_on: date | None


class FundedProgrammeResponse(Strict):
    id: uuid.UUID
    programme_kind: ProgrammeKind
    programme_public_title: str
    currency: Currency
    committed_minor: int
    active_from: date
    active_until: date | None
    milestones: list[MilestoneResponse]


class FundedProgrammeList(Strict):
    items: list[FundedProgrammeResponse]


class SnapshotCreate(Strict):
    funded_programme_id: uuid.UUID


class ImpactFigures(Strict):
    id: uuid.UUID
    funded_programme_id: uuid.UUID
    title: str
    coverage: str
    definition_version: str
    as_of: datetime
    published_at: datetime | None
    total: Figure
    tables: list[FigureTable]


class SnapshotResponse(Strict):
    id: uuid.UUID
    status: SnapshotStatus
    prepared_by_id: uuid.UUID
    published_by_id: uuid.UUID | None
    expires_at: datetime | None
    figures: ImpactFigures


class SnapshotPage(CursorResponse):
    smallest_group: int
    items: list[SnapshotResponse]


class SponsorshipPolicyCreate(Strict):
    code: Annotated[str, text(32, required=True, pattern=r"^[A-Z0-9]+(-[A-Z0-9]+)*$")]
    label: Name
    dpia_reference_code: Annotated[str, text(64, required=True)]
    legal_basis_summary: RequiredText
    allowed_fields: Fields


class SponsorshipPolicyStatus(StrEnum):
    PROPOSED = "proposed"
    IN_FORCE = "in_force"
    ENDED = "ended"


class SponsorshipPolicyResponse(Strict):
    id: uuid.UUID
    code: str
    label: str
    dpia_reference_code: str
    legal_basis_summary: str
    allowed_fields: list[ShareField]
    status: SponsorshipPolicyStatus
    proposed_by_id: uuid.UUID
    approved_by_id: uuid.UUID | None
    approved_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class SponsorshipPolicyPage(CursorResponse):
    items: list[SponsorshipPolicyResponse]


class ConsentingAdult(Strict):
    beneficiary_id: uuid.UUID
    kh_code: str
    full_name: str
    granted_fields: list[ShareField]
    expires_at: datetime
    is_live: bool = Field(description="Whether the consent is in force now. One that is not may be again later.")


class ConsentingAdultList(Strict):
    items: list[ConsentingAdult]


class CardStatus(StrEnum):
    WAITING = "waiting_for_approval"
    PUBLISHED = "published"
    WITHDRAWN = "withdrawn"


class CardCreate(Strict):
    beneficiary_id: uuid.UUID
    display_first_name: Annotated[str, text(60)] = ""
    programme_stage_label: Annotated[str, text(100)] = ""
    approved_narrative: Text = ""


class CardResponse(Strict):
    id: uuid.UUID
    beneficiary_id: uuid.UUID
    status: CardStatus
    agreed_fields: list[ShareField] = Field(description="What the person agreed to share, for whoever approves it.")
    display_first_name: str
    programme_stage_label: str
    approved_narrative: str
    prepared_by_id: uuid.UUID
    approved_by_id: uuid.UUID | None
    published_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class CardPage(CursorResponse):
    items: list[CardResponse]


class EndedConsent(Strict):
    id: uuid.UUID
    beneficiary_id: uuid.UUID
    ended_at: datetime


class SponsoredAdult(Strict):
    id: uuid.UUID
    display_first_name: str
    programme_stage_label: str
    approved_narrative: str
    published_at: datetime


class DonorReport(Strict):
    id: uuid.UUID
    file_name: str
    created_at: datetime


class DonorOverview(Strict):
    """Nothing in it says who anyone is, except the cards of adults who agreed to this donor reading them."""

    partner_code: str
    display_name: str
    smallest_group: int
    programmes: list[FundedProgrammeResponse]
    impact: list[ImpactFigures]
    public_figures: list[PublicFigures]
    reports: list[DonorReport]
    allow_named_sponsorship: bool
    sponsorship_cards: list[SponsoredAdult]


class ConsentGrant(Strict):
    donor_id: uuid.UUID
    policy_id: uuid.UUID = Field(description="The policy whose words were read.")
    fields: Fields
    cross_border_acknowledged: bool = Field(description="Whether they know it may be read outside their country.")
    expires_at: AwareDatetime
    note: Text = ""


class ConsentRevoke(Strict):
    donor_id: uuid.UUID
    note: Text = ""


class ConsentResponse(Strict):
    id: uuid.UUID
    donor_id: uuid.UUID
    policy_id: uuid.UUID
    consent_action: SponsorshipConsentAction
    fields: list[ShareField]
    note: str
    expires_at: datetime | None
    created_at: datetime
    ended_by_staff: bool = Field(description="Whether staff recorded this end because the person asked them to.")


class SponsorshipOffer(Strict):
    donor_id: uuid.UUID
    donor_name: str
    policy_id: uuid.UUID | None
    legal_basis_summary: str
    allowed_fields: list[ShareField]
    can_agree: bool
    is_live: bool = Field(description="Whether the donor may read a card about the person now.")
    answer: ConsentResponse | None


class SponsorshipOfferList(Strict):
    items: list[SponsorshipOffer]

import type { Currency } from '@/lib/money'
import type { ChangeOptions, CursorPage, WriteOptions } from '@/lib/records/types'
import type { CardStatus, PartnerKind, PolicyStatus, ProgrammeKind, ShareField, SnapshotStatus } from '../model/words'

export type { ChangeOptions, CursorPage, WriteOptions }

export interface DonorInput {
  display_name: string
  partner_kind: PartnerKind
  contact_email: string | null
  phone: string
  country_code: string
  billing_address: string
  notes: string
}

export interface Donor extends Omit<DonorInput, 'contact_email'> {
  id: string
  version: number
  partner_code: string
  contact_email: string
  allow_named_sponsorship: boolean
  sponsorship_policy_id: string | null
  archived_at: string | null
  archive_reason: string
  created_at: string
  updated_at: string
}

export interface Milestone {
  id: string
  title: string
  summary: string
  due_on: string | null
  reached_on: string | null
}

export interface FundedProgramme {
  id: string
  programme_kind: ProgrammeKind
  programme_public_title: string
  currency: Currency
  committed_minor: number
  active_from: string
  active_until: string | null
  milestones: Milestone[]
}

export interface ProgrammeInput {
  programme_kind: ProgrammeKind
  programme_id: string
  programme_public_title: string
  currency: Currency
  committed_minor: number
  active_from: string
  active_until: string | null
}

export interface MilestoneInput {
  title: string
  summary: string
  due_on: string | null
  reached_on: string | null
}

/** Something a donor can pay for, as the lists of programmes name it. */
export interface ProgrammeChoice {
  id: string
  name: string
}

export interface Figure {
  label: string
  /** Null when the figure is hidden. */
  value: number | null
  text: string
}

export interface FigureTable {
  key: string
  title: string
  definition: string
  cells: Figure[]
}

export interface FigureSet {
  title: string
  coverage: string
  definition_version: string
  as_of: string
  published_at: string | null
  total: Figure
  tables: FigureTable[]
}

export interface ImpactFigures extends FigureSet {
  id: string
  funded_programme_id: string
}

export interface Snapshot {
  id: string
  status: SnapshotStatus
  prepared_by_id: string
  published_by_id: string | null
  expires_at: string | null
  figures: ImpactFigures
}

export interface SnapshotPage extends CursorPage<Snapshot> {
  smallest_group: number
}

export interface PolicyInput {
  code: string
  label: string
  dpia_reference_code: string
  legal_basis_summary: string
  allowed_fields: ShareField[]
}

export interface SponsorshipPolicy extends PolicyInput {
  id: string
  status: PolicyStatus
  proposed_by_id: string
  approved_by_id: string | null
  approved_at: string | null
  revoked_at: string | null
  created_at: string
}

export interface ConsentingAdult {
  beneficiary_id: string
  kh_code: string
  full_name: string
  granted_fields: ShareField[]
  expires_at: string
  is_live: boolean
}

export interface CardWords {
  display_first_name: string
  programme_stage_label: string
  approved_narrative: string
}

export interface CardInput extends CardWords {
  beneficiary_id: string
}

export interface EndedConsent {
  id: string
  beneficiary_id: string
  ended_at: string
}

export interface SponsorshipCard extends CardInput {
  id: string
  status: CardStatus
  agreed_fields: ShareField[]
  prepared_by_id: string
  approved_by_id: string | null
  published_at: string | null
  revoked_at: string | null
  created_at: string
}

export interface DonorReport {
  id: string
  file_name: string
  created_at: string
}

export interface DonorOverview {
  partner_code: string
  display_name: string
  smallest_group: number
  programmes: FundedProgramme[]
  impact: ImpactFigures[]
  public_figures: (FigureSet & { source: string })[]
  reports: DonorReport[]
  allow_named_sponsorship: boolean
  sponsorship_cards: (CardWords & { id: string; published_at: string })[]
}

export interface ConsentAnswer {
  id: string
  donor_id: string
  policy_id: string
  consent_action: 'GRANTED' | 'REVOKED'
  fields: ShareField[]
  note: string
  expires_at: string | null
  created_at: string
  ended_by_staff: boolean
}

/** A donor whose programme reaches this person, and what the person answered them last. */
export interface SponsorshipOffer {
  donor_id: string
  donor_name: string
  policy_id: string | null
  legal_basis_summary: string
  allowed_fields: ShareField[]
  can_agree: boolean
  is_live: boolean
  answer: ConsentAnswer | null
}

export interface ConsentInput {
  donor_id: string
  policy_id: string
  fields: ShareField[]
  cross_border_acknowledged: boolean
  expires_at: string
  note: string
}

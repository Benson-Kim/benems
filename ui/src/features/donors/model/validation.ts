import type { CardInput, ConsentingAdult, ConsentInput, DonorInput, MilestoneInput, PolicyInput, ProgrammeInput } from '../api/types'
import type { ShareField } from './words'

export const MAX_NAME = 150
export const MAX_TITLE = 150
export const MAX_TEXT = 2000
export const MAX_ADDRESS = 500
export const MAX_FIRST_NAME = 60
export const MAX_STAGE = 100
export const MAX_CODE = 32
export const MAX_REFERENCE = 64
/** One day less than the server allows, so the end of the last day still counts. */
export const LONGEST_CONSENT_DAYS = 365

const COUNTRY_RE = /^[A-Z]{2}$/
const CODE_RE = /^[A-Z0-9]+(?:-[A-Z0-9]+)*$/

/** The organization's clock is always three hours ahead of UTC. */
export const endOfDay = (day: string) => (day ? `${day}T23:59:00+03:00` : '')

const LEAST_PHONE_DIGITS = 9

export function donorProblem({ display_name, contact_email, phone, country_code }: DonorInput): string | null {
  if (!display_name.trim()) return 'Give the donor a name.'
  if (contact_email && !contact_email.includes('@')) return 'Enter a full email address, or leave it blank.'
  if (phone.trim() && phone.replace(/\D/g, '').length < LEAST_PHONE_DIGITS) return 'Enter the full phone number, or leave it blank.'
  if (country_code && !COUNTRY_RE.test(country_code)) return 'Use the two letters of the country, such as KE.'
  return null
}

export function programmeProblem(input: ProgrammeInput): string | null {
  if (!input.programme_id) return 'Choose what the donor pays for.'
  if (!input.programme_public_title.trim()) return 'Give it the title the donor sees.'
  if (input.committed_minor <= 0) return 'Enter the amount the donor committed.'
  if (!input.active_from) return 'Choose the day the support starts.'
  if (input.active_until && input.active_until < input.active_from) return 'The support must end after it starts.'
  return null
}

export const milestoneProblem = ({ title }: MilestoneInput): string | null => (title.trim() ? null : 'Say what will be reached.')

export function policyProblem(input: PolicyInput): string | null {
  if (!CODE_RE.test(input.code)) return 'Use capital letters, numbers and single hyphens for the code.'
  if (!input.label.trim()) return 'Give the policy a name.'
  if (!input.dpia_reference_code.trim()) return 'Enter the reference of the data protection assessment.'
  if (!input.legal_basis_summary.trim()) return 'Say what allows this. Adults read these words before they agree.'
  return input.allowed_fields.length > 0 ? null : 'Choose at least one thing a card may hold.'
}

const cardField: Record<ShareField, keyof Omit<CardInput, 'beneficiary_id'>> = {
  first_name: 'display_first_name',
  programme_stage: 'programme_stage_label',
  narrative: 'approved_narrative',
}

/** Only what the adult agreed to is sent, whatever was typed before another adult was chosen. */
export function cardInput(adult: ConsentingAdult, words: Omit<CardInput, 'beneficiary_id'>): CardInput {
  const input: CardInput = { beneficiary_id: adult.beneficiary_id, display_first_name: '', programme_stage_label: '', approved_narrative: '' }
  for (const field of adult.granted_fields) input[cardField[field]] = words[cardField[field]].trim()
  return input
}

export const cardProblem = (input: CardInput): string | null =>
  input.display_first_name || input.programme_stage_label || input.approved_narrative ? null : 'Write at least one thing for the donor to read.'

export function consentProblem(input: ConsentInput): string | null {
  if (input.fields.length === 0) return 'Choose at least one thing this donor may read.'
  if (!input.expires_at) return 'Choose the last day this donor may read it.'
  return input.cross_border_acknowledged ? null : 'Confirm that you know the donor may read it in another country.'
}

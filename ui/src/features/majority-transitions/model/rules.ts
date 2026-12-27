import type { ConsentInput, InviteInput, MajorityCase, OwnConsent, VerifyInput } from '../api/types'
import type { ConsentAction, ConsentPurpose } from './words'

export const MAX_REFERENCE = 200
export const MAX_EMAIL = 254
const EARLIEST_YEAR = 1950
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

/** A year alone is enough where the document shows no exact date. */
export function verifyInput(reference: string, birthDate: string, birthYear: string, note: string): VerifyInput {
  const year = birthYear.trim()
  return {
    evidence_document_ref: reference.trim(),
    date_of_birth: birthDate || null,
    birth_year: !birthDate && year ? Number(year) : null,
    note: note.trim(),
  }
}

export function verifyProblem({ evidence_document_ref, date_of_birth, birth_year }: VerifyInput): string | null {
  if (!evidence_document_ref) return 'Say where the document that shows the birth date is kept.'
  if (date_of_birth) return null
  if (birth_year === null) return 'Enter the birth date, or the year if the document shows no exact date.'
  return Number.isInteger(birth_year) && birth_year >= EARLIEST_YEAR ? null : 'Enter the year with four digits.'
}

export function inviteProblem({ email, reason }: InviteInput): string | null {
  if (email !== undefined && !EMAIL_RE.test(email.trim())) return 'Enter the email address of the new adult.'
  return reason.trim() ? null : 'Give a reason for opening the portal.'
}

/** Whoever confirmed the age cannot also open the portal, and an invitation that ran out can be sent again. */
export function mayInvite(row: MajorityCase, accountId: string, now: number): boolean {
  if (row.verified_by_id === accountId) return false
  if (row.status === 'verified_eligible') return true
  return row.status === 'portal_invited' && row.invitation_expires_at !== null && Date.parse(row.invitation_expires_at) <= now
}

export type Answers = Partial<Record<ConsentPurpose, ConsentAction>>

/** Nothing is answered for someone: every question needs their own answer, and the required ones a yes. */
export function consentProblem({ questions }: OwnConsent, answers: Answers): string | null {
  if (questions.some(({ purpose }) => !answers[purpose])) return 'Answer every question.'
  if (questions.some(({ purpose, required }) => required && answers[purpose] !== 'granted')) {
    return 'The portal cannot open unless you agree to the required question. Talk to the programme if you do not want to.'
  }
  return null
}

export const consentInput = ({ policy_version, questions }: OwnConsent, answers: Answers, note: string): ConsentInput => ({
  policy_version,
  answers: questions.flatMap(({ purpose }) => {
    const action = answers[purpose]
    return action ? [{ purpose, action }] : []
  }),
  note: note.trim(),
})

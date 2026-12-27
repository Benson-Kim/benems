import type { CursorPage } from '@/lib/records/types'
import type { ConsentAction, ConsentPurpose, MajorityStatus } from '../model/words'

export type { CursorPage }

export interface MajorityCase {
  id: string
  version: number
  beneficiary_id: string
  kh_code: string
  full_name: string
  school_name: string
  stage: string
  status: MajorityStatus
  date_of_birth: string | null
  birth_year: number | null
  verified_by_id: string | null
  verified_at: string | null
  verification_note: string
  evidence_document_ref: string
  decision_note: string
  invitation_expires_at: string | null
  /** An account is linked already, so it is asked and nothing is sent. */
  has_account: boolean
  completed_at: string | null
  guardian_grants_sunset: number
  created_at: string
  updated_at: string
}

export interface VerifyInput {
  /** Where the document is kept, never what it says. */
  evidence_document_ref: string
  date_of_birth: string | null
  birth_year: number | null
  note: string
}

export interface InviteInput {
  /** Left out for someone whose account is already linked. */
  email?: string
  reason: string
}

export interface OwnConsent {
  /** Null when nobody asked this person. */
  id: string | null
  status: 'not_asked' | 'waiting' | 'given'
  policy_version: string
  questions: { purpose: ConsentPurpose; required: boolean }[]
  completed_at: string | null
}

export interface ConsentInput {
  policy_version: string
  answers: { purpose: ConsentPurpose; action: ConsentAction }[]
  note: string
}

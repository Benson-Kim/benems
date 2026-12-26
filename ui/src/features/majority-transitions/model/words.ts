export const MAJORITY_STATUSES = ['pending_verification', 'verified_eligible', 'portal_invited', 'adult_consent_pending', 'completed'] as const
export type MajorityStatus = (typeof MAJORITY_STATUSES)[number]
export type ConsentPurpose = 'programme_records' | 'programme_contact' | 'public_stories'
export type ConsentAction = 'granted' | 'declined'

export const statusWords: Record<MajorityStatus, string> = {
  pending_verification: 'Birth date to confirm',
  verified_eligible: 'Ready to invite',
  portal_invited: 'Invited',
  adult_consent_pending: 'Waiting for consent',
  completed: 'Done',
}

export const statusTone: Record<MajorityStatus, string> = {
  pending_verification: 'bg-warning/10 text-warning',
  verified_eligible: 'bg-warning/10 text-warning',
  portal_invited: 'bg-surface-muted text-ink-soft',
  adult_consent_pending: 'bg-surface-muted text-ink-soft',
  completed: 'bg-success/10 text-success',
}

export const purposeWords: Record<ConsentPurpose, string> = {
  programme_records: 'Keep my records so the programme can support me',
  programme_contact: 'Contact me about events, surveys and opportunities',
  public_stories: 'Tell my story in public, such as on the website or in reports',
}

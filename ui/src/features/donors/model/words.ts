export const PARTNER_KINDS = ['individual', 'foundation', 'institutional'] as const
export type PartnerKind = (typeof PARTNER_KINDS)[number]
export const PROGRAMME_KINDS = ['fund_pool', 'scholarship_cycle', 'programme_event'] as const
export type ProgrammeKind = (typeof PROGRAMME_KINDS)[number]
export const SHARE_FIELDS = ['first_name', 'programme_stage', 'narrative'] as const
export type ShareField = (typeof SHARE_FIELDS)[number]
export type SnapshotStatus = 'draft' | 'published' | 'discarded'
export type CardStatus = 'waiting_for_approval' | 'published' | 'withdrawn'
export type PolicyStatus = 'proposed' | 'in_force' | 'ended'

export const partnerKindWords: Record<PartnerKind, string> = { individual: 'Individual', foundation: 'Foundation', institutional: 'Institution' }
export const programmeKindWords: Record<ProgrammeKind, string> = {
  fund_pool: 'Fund pool',
  scholarship_cycle: 'Scholarship round',
  programme_event: 'Event or mission trip',
}
export const shareFieldWords: Record<ShareField, string> = {
  first_name: 'Your first name',
  programme_stage: 'Where you are in the programme, such as college',
  narrative: 'A short story about you, written by staff',
}
const agreedPartWords: Record<ShareField, string> = { first_name: 'first name', programme_stage: 'stage in the programme', narrative: 'a story' }
export const agreedTo = (fields: readonly ShareField[]) => `Agreed to share: ${fields.map((field) => agreedPartWords[field]).join(', ')}.`

const GOOD = 'bg-success/10 text-success'
const WAITING = 'bg-warning/10 text-warning'
const ENDED = 'bg-surface-muted text-ink-soft'

interface Badge {
  label: string
  tone: string
}

export const snapshotBadge: Record<SnapshotStatus, Badge> = {
  draft: { label: 'Draft', tone: WAITING },
  published: { label: 'Published', tone: GOOD },
  discarded: { label: 'Discarded', tone: ENDED },
}
export const cardBadge: Record<CardStatus, Badge> = {
  waiting_for_approval: { label: 'Waiting for approval', tone: WAITING },
  published: { label: 'Shown to the donor', tone: GOOD },
  withdrawn: { label: 'Withdrawn', tone: ENDED },
}
export const policyBadge: Record<PolicyStatus, Badge> = {
  proposed: { label: 'Waiting for approval', tone: WAITING },
  in_force: { label: 'In force', tone: GOOD },
  ended: { label: 'Ended', tone: ENDED },
}

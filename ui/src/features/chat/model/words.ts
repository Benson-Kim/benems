import type { Capacity, ChannelPolicy, MinorPolicy, Referral, ReportStatus, RoomKind, RoomSummary, ScanVerdict } from '../api/types'

export const ROOM_KINDS: Record<RoomKind, string> = {
  direct: 'Two people',
  graduate_support: 'About a graduate',
  safeguarded_beneficiary: 'Safeguarding a beneficiary',
  committee: 'Committee',
  stakeholder: 'Donor partner',
}

export const CAPACITIES: Record<Capacity, string> = {
  member: 'Member',
  beneficiary: 'Beneficiary',
  guardian: 'Guardian',
  supervisor: 'Supervisor',
}

export const REPORT_STATUSES: Record<ReportStatus, string> = { open: 'New', under_review: 'Under review', closed: 'Closed' }

export const VERDICTS: Record<ScanVerdict, string> = {
  pending_av_scan: 'Waiting to be checked',
  clean: 'Checked, nothing harmful found',
  infected: 'Harmful, cannot be opened',
  manifest_mismatch: 'Not the file that was sent',
  missing: 'No longer stored',
  could_not_check: 'Could not be checked',
}

export const MINOR_POLICIES: Record<MinorPolicy, string> = {
  guardian_only: 'Through their guardian only',
  two_adult_franked_e2ee: 'In encrypted conversations two vetted adults watch over',
  two_adult_server_audited: 'In conversations staff can read, with two vetted adults',
}

const REFERRAL_STATUSES: Record<string, string> = {
  proposed: 'Waiting for a second custodian',
  rejected: 'Rejected',
  ready: 'Ready to collect',
  delivered: 'Collected',
  given_up: 'Could not be prepared',
}
export const referralStatus = ({ status }: Referral) => REFERRAL_STATUSES[status] ?? 'Being prepared'

const POLICY_STATUSES: Record<string, string> = { proposed: 'Waiting for a second custodian', active: 'In force', rejected: 'Rejected', replaced: 'Replaced' }
export const policyStatus = ({ status }: ChannelPolicy) => POLICY_STATUSES[status] ?? status

/** Its title, or else the names of the others in it. */
export function roomName({ title, people }: Pick<RoomSummary, 'title' | 'people'>, ownId: string): string {
  if (title) return title
  const others = people.filter((person) => person.user_id !== ownId).map((person) => person.name || 'Someone')
  return others.length > 0 ? others.join(', ') : 'Only you'
}

export const nameIn = ({ people }: Pick<RoomSummary, 'people'>, userId: string): string =>
  people.find((person) => person.user_id === userId)?.name || 'Someone who left'

export const isUnread = (room: RoomSummary) => room.last_seq > room.last_read_seq

import { formatDateTime } from '@/lib/dates'
import type { RoomNote, ShownMessage } from './workerProtocol'
import type { Capacity, ChannelPolicy, MinorPolicy, Referral, ReportStatus, Room, RoomKind, RoomSummary, ScanVerdict } from '../api/types'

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

/** Who among the people that handle reports can read a concern. It is kept only from someone it names, or from those in
 * the conversation it is about. */
export function readersOf({ isNamed, hasRoom }: { isNamed: boolean; hasRoom: boolean }): string {
  if (isNamed) return 'The person you named cannot read it.'
  if (hasRoom) return 'You named nobody, so nobody who has been in this conversation can read it.'
  return 'You named nobody, so everyone who handles reports can read it, even if it is about one of them.'
}

export const nameIn = ({ people }: Pick<RoomSummary, 'people'>, userId: string): string =>
  people.find((person) => person.user_id === userId)?.name || 'Someone who left'

/** Keeps the direction a name is written in to the name, where only plain text fits. */
export const apart = (name: string) => `\u2068${name}\u2069`

const MOST_NAMED = 3

/** Said before somebody writes, because whoever joins the encryption later never gets what was written earlier. */
export function whoCannotReadYet({ people, devices, leaves }: Pick<Room, 'people' | 'devices' | 'leaves'>, ownId: string): string | null {
  const inside = new Set(leaves.map((leaf) => leaf.device_id))
  const reading = new Set(devices.filter((device) => !device.is_revoked && inside.has(device.id)).map((device) => device.user_id))
  const names = people.filter(({ user_id }) => user_id !== ownId && !reading.has(user_id)).map(({ name }) => (name ? apart(name) : 'Someone'))
  if (names.length === 0) return null
  const rest = names.length - MOST_NAMED
  const shown = rest > 0 ? [...names.slice(0, MOST_NAMED), rest === 1 ? '1 other person' : `${rest} other people`] : names
  const who = shown.length > 1 ? `${shown.slice(0, -1).join(', ')} and ${shown.at(-1)}` : shown[0]
  return `${who} cannot read what you write now. They have to open this conversation in their own browser first, and will only see what is written after that.`
}

interface NoteLine {
  /** Null for the person reading. */
  name: string | null
  text: string
}

/** A mark in the conversation, one line for each person it is about. */
export function linesOf(note: RoomNote, room: Pick<RoomSummary, 'people'>, ownId: string): NoteLine[] {
  const about = (ids: readonly string[], theirs: string, own: string) =>
    ids.map((id): NoteLine => (id === ownId ? { name: null, text: `You ${own}` } : { name: nameIn(room, id), text: theirs }))
  return [
    ...about(note.joined, 'can read this conversation from here on', 'can read this conversation from here on'),
    ...about(note.added_device, 'uses one more device', 'use one more device'),
    ...about(note.removed_device, 'uses one device less', 'use one device less'),
    ...about(note.left, 'can no longer read what is written', 'can no longer read what is written'),
    ...(note.restored
      ? [{ name: null, text: 'The server was put back to an earlier copy here. It no longer has the messages just above, and some may be missing below' }]
      : []),
  ]
}

export function whatLeavingMeans(isGroup: boolean): string {
  const next = isGroup
    ? 'You get no new messages from it. Someone who manages it would have to add you again.'
    : 'You get no new messages from it, and nobody can add you again. You can start a new one.'
  return `${next} Report any message you want looked at before you leave.`
}

export const MAX_NOTES = 8000

interface Copied {
  notes: string
  /** What became of the message, so nobody takes for sent what is not. */
  remark: string
}

/** A message in words, for a report that cannot prove it. Only the message is ever shortened, not what the person wrote. */
export function inWords({ text, sent_at, files }: ShownMessage, notes: string): Copied {
  const own = notes.trim()
  const withoutFiles = files.length > 0 ? ' What was attached to it is not part of this report.' : ''
  const start = `Message sent on ${formatDateTime(sent_at)}${files.length > 0 ? ', with a file' : ''}:\n`
  const space = MAX_NOTES - start.length - own.length - 2
  if (space < 1) return { notes: own, remark: `Your own words leave no room for the message, so it is not in this report. Shorten them and say what it said.${withoutFiles}` }
  // Half of a character that takes two places cannot be sent
  const isShortened = text.length > space
  const said = isShortened ? `${text.slice(0, space - 1).replace(/[\uD800-\uDBFF]$/, '')}…` : text
  return {
    notes: [start + said, own].filter(Boolean).join('\n\n'),
    remark: `The message is copied below${isShortened ? ' as far as it fits' : ''}.${withoutFiles}`,
  }
}

export const isUnread = (room: RoomSummary) => room.last_seq > room.last_read_seq

import type { Call, CallPerson, CallRole, EndedReason, MeetingKind } from '../api/types'

export const MEETING_KINDS: Record<MeetingKind, string> = {
  direct_1to1: 'Call',
  committee_meeting: 'Committee meeting',
  school_liaison: 'School liaison call',
  donor_briefing: 'Donor briefing',
  safeguarded_minor: 'Protected call with a young person',
  board_governance: 'Board meeting',
}

export const ROLES: Record<CallRole, string> = {
  host: 'Host',
  co_host: 'Co-host',
  supervisor: 'Supervisor',
  participant: '',
  guest: 'Guest',
}

const ENDINGS: Record<EndedReason, string> = {
  ended_by_host: 'The host ended this call.',
  everyone_left: 'Everyone left this call.',
  not_answered: 'Nobody answered.',
  chaperone_minimum_lost: 'This call ended because two vetted adults were no longer watching over it.',
  media_server_unreachable: 'This call ended because its connection was lost.',
  removal_failed: 'This call ended to protect it, because someone who was taken out could not be disconnected.',
  cancelled: 'This call was cancelled.',
}

export const endingOf = ({ ended_reason }: Pick<Call, 'ended_reason'>) => (ended_reason ? ENDINGS[ended_reason] : 'This call has ended.')

export const callName = ({ topic, kind }: Pick<Call, 'topic' | 'kind'>) => topic || MEETING_KINDS[kind]

export const personName = ({ name }: Pick<CallPerson, 'name'>) => name || 'Someone'

export const isEncrypted = ({ encryption_mode }: Pick<Call, 'encryption_mode'>) => encryption_mode === 'sframe_e2ee'

export const isInside = ({ state }: Pick<CallPerson, 'state'>) => state === 'admitted' || state === 'connected'

export const leadsCall = (person: Pick<CallPerson, 'role'> | null) => person?.role === 'host' || person?.role === 'co_host'

/** A pause comes from the server, and distrust from this device. Either is enough. */
export const isSilent = ({ isPaused, distrust }: { isPaused: boolean; distrust: string | null }) => isPaused || distrust !== null

const SILENT = 'Nothing is sent or heard, because'

/** Refusals of the keeper of keys after which nobody can say who is listening. */
export const UNTRUSTED: Partial<Record<string, string>> & { forked_log: string } = {
  forked_log: `${SILENT} the server showed two lists of device keys. Leave the call and tell KenyaHELP in person or by phone.`,
  stranger: `${SILENT} someone who is not listed in the conversation could listen. Leave the call and tell KenyaHELP by phone.`,
}

/** Refusals that keep this device on its old keys. The words of the conversation are about a message that was not sent. */
const KEYS_REFUSED: Partial<Record<string, string>> = {
  keys_changed: 'Someone you compared numbers with has a new device. Accept it under Messages first.',
  needs_log: 'The server does not show this browser every device key. If this stays, leave the call and tell KenyaHELP in person or by phone.',
}

const STILL_HEARD = 'Meanwhile you may not hear the others, and some of them may still hear you.'

export function keysRefused(code: string | null, message: string, isSending: boolean): string {
  const reason = KEYS_REFUSED[code ?? '']
  if (!reason) return message
  return isSending ? `${reason} ${STILL_HEARD}` : reason
}

/** Two bytes make one group, so two codes that look the same are the same. */
export function safetyCode(sas: Uint8Array): string[] {
  const groups: string[] = []
  for (let at = 0; at + 1 < sas.length; at += 2) groups.push(String(sas[at] * 256 + sas[at + 1]).padStart(5, '0'))
  return groups
}

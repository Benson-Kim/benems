import { isServerApiMode } from '@/lib/apiMode'
import { registerSessionTeardown } from '@/lib/sessionTeardown'
import { teamMemberStore } from '@/lib/teamMembers'

export interface OwnGraduate {
  readonly id: string
  readonly name: string
}

let linked: OwnGraduate | null = null
const listeners = new Set<() => void>()

/** The server says which graduate record this account is linked to; the browser never works it out. */
export function rememberOwnGraduate(record: OwnGraduate | null): void {
  if (record?.id === linked?.id && record?.name === linked?.name) return
  linked = record && { id: record.id, name: record.name }
  for (const listener of [...listeners]) listener()
}

registerSessionTeardown('own-graduate', () => rememberOwnGraduate(null))

/** Calls `listener` when the signed-in person's graduate record may have changed. */
export function subscribeOwnGraduate(listener: () => void): () => void {
  if (!isServerApiMode) return teamMemberStore.subscribe(listener)
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

/**
 * The linked record as the server names it. Kept apart from the staff's records, because the server never
 * opens a person's own record to them as staff.
 */
export const linkedOwnGraduate = (): OwnGraduate | null => linked

/** The graduate record of the signed-in person, or an empty string when there is none. */
export function ownGraduateIdOf(memberId: string): string {
  if (isServerApiMode) return linked?.id ?? ''
  const member = teamMemberStore.get(memberId)
  return member && !member.archivedAt && typeof member.graduateId === 'string' ? member.graduateId.trim() : ''
}

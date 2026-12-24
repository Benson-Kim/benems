import { isServerApiMode } from '@/lib/apiMode'
import { registerSessionTeardown } from '@/lib/sessionTeardown'
import { teamMemberStore } from '@/lib/teamMembers'

let linkedRecordId = ''
const listeners = new Set<() => void>()

/** The server says which graduate record this account is linked to; the browser never works it out. */
export function rememberOwnGraduate(beneficiaryId: string): void {
  if (beneficiaryId === linkedRecordId) return
  linkedRecordId = beneficiaryId
  for (const listener of [...listeners]) listener()
}

registerSessionTeardown('own-graduate', () => rememberOwnGraduate(''))

/** Calls `listener` when the answer of `ownGraduateIdOf` may have changed. */
export function subscribeOwnGraduate(listener: () => void): () => void {
  if (!isServerApiMode) return teamMemberStore.subscribe(listener)
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

/** The graduate record of the signed-in person, or an empty string when there is none. */
export function ownGraduateIdOf(memberId: string): string {
  if (isServerApiMode) return linkedRecordId
  const member = teamMemberStore.get(memberId)
  return member && !member.archivedAt && typeof member.graduateId === 'string' ? member.graduateId.trim() : ''
}

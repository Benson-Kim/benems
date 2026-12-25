import { authApi } from '@/lib/authApi'
import { StepUpRequiredError, UserFacingError } from '@/lib/errors'
import { registerMockReset, type StoredRecord } from '@/lib/mockStore'
import { signedInUser } from '@/lib/session'
import { ConflictError, NotFoundError } from '@/lib/storeTypes'
import { teamMemberStore } from '@/lib/teamMembers'
import type { PersonRef, Ref } from './types'

const replays = new Map<string, unknown>()
registerMockReset('financeReplays', () => replays.clear())

/** A retry with the same key gets the first answer back, as the server does. */
export async function once<T>(key: string, change: () => Promise<T>): Promise<T> {
  const mine = `${signedInUser.memberId}:${key}`
  if (replays.has(mine)) return replays.get(mine) as T
  const answer = await change()
  replays.set(mine, answer)
  return answer
}

export const refuse = (code: string, message: string): never => {
  throw new UserFacingError(message, { code })
}

export function check(problem: string | null) {
  if (problem) refuse('validation_failed', problem)
}

export function requireStepUp() {
  if (!authApi.hasRecentStepUp()) throw new StepUpRequiredError()
}

/** Whether they may open it is decided before the version, so a stale version never reveals a record. */
export function opened<T extends Ref>(record: T | null, mayOpen: boolean, version?: number): T {
  if (!record || !mayOpen) throw new NotFoundError()
  if (version !== undefined && record.version !== version) throw new ConflictError(null)
  return record
}

export const signedInPerson = (): PersonRef => ({ id: signedInUser.memberId, name: signedInUser.name })

/** The older records keep only the names of the people who worked on them. */
export const personNamed = (name: string): PersonRef => {
  if (name === signedInUser.name) return signedInPerson()
  return { id: teamMemberStore.list().find((m) => m.name === name)?.id ?? '', name }
}

export const archiveOf = (r: StoredRecord) => ({ id: r.id, version: r.version, archived_at: r.archivedAt, archive_reason: r.archiveReason ?? '' })

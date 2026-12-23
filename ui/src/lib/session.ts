import { useSyncExternalStore } from 'react'
import type { DutyScope } from './missionTypes'
import { roleNames } from './roleDefinitions'

export interface ViewAs {
  role: string
  scope: DutyScope[]
}

export interface SignedInUserSnapshot {
  readonly memberId: string
  readonly name: string
  readonly initials: string
  readonly role: string
  readonly scope: readonly DutyScope[]
}

const storageKey = 'benems.mock.viewAs'
const NON_ORG_ROLES = new Set(['Graduate', 'School representative'])
const systemAdmin: ViewAs = { role: 'System Admin', scope: [Object.freeze({ kind: 'ORGANIZATION' as const })] }

const isScope = (s: unknown): s is DutyScope => {
  const v = s as Record<string, unknown> | null
  if (!v || typeof v !== 'object') return false
  if (v.kind === 'ORGANIZATION') return true
  if (v.kind === 'EVENT') return typeof v.eventId === 'string' && v.eventId.trim().length > 0
  return v.kind === 'SCHOOL' && typeof v.schoolName === 'string' && v.schoolName.trim().length > 0
}

function sanitizeScopes(scopes: readonly DutyScope[]): DutyScope[] {
  const cleaned = scopes.map((s): DutyScope => {
    if (s.kind === 'ORGANIZATION') return Object.freeze({ kind: 'ORGANIZATION' })
    if (s.kind === 'EVENT') return Object.freeze({ kind: 'EVENT', eventId: s.eventId.trim() })
    return Object.freeze({ kind: 'SCHOOL', schoolName: s.schoolName.trim() })
  })
  return Object.freeze(cleaned) as unknown as DutyScope[]
}

function isValidViewAs(value: unknown): value is ViewAs {
  if (!value || typeof value !== 'object') return false
  const candidate = value as Partial<ViewAs>
  if (
    typeof candidate.role !== 'string' ||
    !(roleNames as readonly string[]).includes(candidate.role) ||
    !Array.isArray(candidate.scope) ||
    !candidate.scope.every(isScope)
  ) {
    return false
  }
  if (NON_ORG_ROLES.has(candidate.role) && candidate.scope.some((s) => s.kind === 'ORGANIZATION')) {
    return false
  }
  return true
}

function readViewAs(): ViewAs {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(storageKey) ?? 'null')
    if (isValidViewAs(parsed)) {
      return { role: parsed.role, scope: sanitizeScopes(parsed.scope) }
    }
  } catch {
    return systemAdmin
  }
  return systemAdmin
}

let viewAs = readViewAs()
const listeners = new Set<() => void>()

const identityFor = (role: string) =>
  role === 'Graduate' || role === 'Selected graduate facilitator'
    ? { memberId: 'TM-04', name: 'Grace Njeri', initials: 'GN' }
    : { memberId: 'VOL-001', name: 'Grace Wanjiku', initials: 'GW' }

let snapshot: SignedInUserSnapshot = {
  ...identityFor(viewAs.role),
  role: viewAs.role,
  scope: viewAs.scope,
}

const scopesEqual = (a: readonly DutyScope[], b: readonly DutyScope[]): boolean =>
  a.length === b.length &&
  a.every((left, i) => {
    const right = b[i]
    if (left.kind !== right.kind) return false
    if (left.kind === 'EVENT' && right.kind === 'EVENT') return left.eventId === right.eventId
    if (left.kind === 'SCHOOL' && right.kind === 'SCHOOL') return left.schoolName === right.schoolName
    return true
  })

const refreshSnapshot = (): boolean => {
  if (snapshot.role === viewAs.role && scopesEqual(snapshot.scope, viewAs.scope)) return false
  snapshot = {
    ...identityFor(viewAs.role),
    role: viewAs.role,
    scope: viewAs.scope,
  }
  return true
}

const notify = () => {
  if (!refreshSnapshot()) return
  for (const listener of [...listeners]) listener()
}

if (typeof window !== 'undefined') {
  window.addEventListener('storage', (event) => {
    if (event.key !== null && event.key !== storageKey) return
    viewAs = readViewAs()
    notify()
  })
}

export const signedInUser = {
  get memberId() {
    return snapshot.memberId
  },
  get name() {
    return snapshot.name
  },
  get initials() {
    return snapshot.initials
  },
  get role() {
    return viewAs.role
  },
  get scope(): readonly DutyScope[] {
    return viewAs.scope
  },
}

export function setViewAs(next: ViewAs | null) {
  const validated = next && isValidViewAs(next) ? { role: next.role, scope: sanitizeScopes(next.scope) } : null
  viewAs = validated ?? systemAdmin
  try {
    if (validated) localStorage.setItem(storageKey, JSON.stringify(validated))
    else localStorage.removeItem(storageKey)
  } catch {
    // Ignore storage errors (private browsing, quota).
  }
  notify()
}

export function subscribeSession(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function getSignedInUserSnapshot(): SignedInUserSnapshot {
  return snapshot
}

const scopeToken = (s: DutyScope): string =>
  s.kind === 'ORGANIZATION'
    ? 'ORG'
    : s.kind === 'EVENT'
      ? `EVENT:${encodeURIComponent(s.eventId)}`
      : `SCHOOL:${encodeURIComponent(s.schoolName)}`

/** Collision-free identity key covering memberId, role, and operational scope for privilege-boundary resets. */
export function sessionIdentityKey(user: Pick<SignedInUserSnapshot, 'memberId' | 'role' | 'scope'>): string {
  return `${encodeURIComponent(user.memberId)}|${encodeURIComponent(user.role)}|${user.scope.map(scopeToken).join(',')}`
}

/** Reactive hook so components re-render immediately when PreviewAs / setViewAs changes. */
export function useSignedInUser(): SignedInUserSnapshot {
  return useSyncExternalStore(subscribeSession, getSignedInUserSnapshot, getSignedInUserSnapshot)
}

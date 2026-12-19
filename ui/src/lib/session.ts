import type { DutyScope } from './missionTypes'

export interface ViewAs {
  role: string
  scope: DutyScope[]
}

const storageKey = 'benems.mock.viewAs'
const systemAdmin: ViewAs = { role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }] }

const isScope = (s: unknown): s is DutyScope => {
  const v = s as Record<string, unknown> | null
  if (!v || typeof v !== 'object') return false
  if (v.kind === 'ORGANIZATION') return true
  if (v.kind === 'EVENT') return typeof v.eventId === 'string'
  return v.kind === 'SCHOOL' && typeof v.schoolName === 'string'
}

function readViewAs(): ViewAs {
  try {
    const parsed = JSON.parse(localStorage.getItem(storageKey) ?? 'null') as Partial<ViewAs> | null
    if (parsed && typeof parsed.role === 'string' && Array.isArray(parsed.scope) && parsed.scope.every(isScope)) {
      return { role: parsed.role, scope: parsed.scope }
    }
  } catch {
    return systemAdmin
  }
  return systemAdmin
}

let viewAs = readViewAs()

export const signedInUser = {
  memberId: 'VOL-001',
  name: 'Grace Wanjiku',
  initials: 'GW',
  get role() {
    return viewAs.role
  },
  get scope(): readonly DutyScope[] {
    return viewAs.scope
  },
}

export function setViewAs(next: ViewAs | null) {
  viewAs = next ?? systemAdmin
  try {
    if (next) localStorage.setItem(storageKey, JSON.stringify(next))
    else localStorage.removeItem(storageKey)
  } catch {
    return
  }
}

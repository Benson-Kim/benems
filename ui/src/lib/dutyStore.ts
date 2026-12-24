import { isServerApiMode } from './apiMode'
import type { DutyAssignment } from './missionTypes'
import { createMockStore, type StoredRecord } from './mockStore'
import { dutyAssignments } from './teamData'

export interface StoredDuty extends DutyAssignment, StoredRecord {}

const idOf = (n: number) => `DA-${String(n).padStart(2, '0')}`

// Browser-only in every mode: the real server has its own endpoints for duties.
export const dutyStore = createMockStore<StoredDuty>({
  key: 'duties',
  revision: 1,
  seed: dutyAssignments.map((d) => ({ ...d, version: 1, archivedAt: null })),
  nextId: (taken) => {
    let n = taken.size + 1
    while (taken.has(idOf(n))) n += 1
    return idOf(n)
  },
  apiStore: null,
})

// A store follows other tabs only while something listens to it. Otherwise this tab would check a change
// against its own old copy, accept it, and save over what the other tab did.
if (!isServerApiMode) dutyStore.subscribe(() => undefined)

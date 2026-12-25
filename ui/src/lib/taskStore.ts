import { createMockStore, type StoredRecord } from './mockStore'
import { loadedOnDemand } from './serverRecords'
import type { Task } from './missionTypes'
import { tasks } from './teamData'

export interface TaskChange {
  at: string
  actor: string
  kind: 'CREATED' | 'ASSIGNED' | 'TRANSITION'
  from: string | null
  to: string
  reason: string | null
}

export interface StoredTask extends Task, StoredRecord {
  history: readonly TaskChange[]
}

const idOf = (n: number) => `TK-${String(n).padStart(2, '0')}`

export const taskStore = createMockStore<StoredTask>({
  key: 'tasks',
  serverStore: loadedOnDemand<StoredTask>(),
  revision: 1,
  seed: tasks.map((t) => ({ ...t, version: 1, archivedAt: null, history: [] })),
  nextId: (taken) => {
    let n = taken.size + 1
    while (taken.has(idOf(n))) n += 1
    return idOf(n)
  },
})

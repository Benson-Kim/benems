import { standaloneEvents } from './eventData'
import { missionTrips } from './missionData'
import { useSyncExternalStore } from 'react'
import { createMockStore, type StoredRecord } from './mockStore'
import { loadedOnDemand } from './serverRecords'
import type { EventRecord, EventType, MissionTrip } from './missionTypes'

export type StoredMission = MissionTrip & StoredRecord & { type: 'MISSION_TRIP' }
export type StoredEvent = Omit<EventRecord, 'type'> & StoredRecord & { type: Exclude<EventType, 'MISSION_TRIP'> }
export type EventEntry = StoredMission | StoredEvent

export const isMission = (entry: EventEntry): entry is StoredMission => entry.type === 'MISSION_TRIP'

const seed: EventEntry[] = [
  ...missionTrips.map((t) => ({ ...t, type: 'MISSION_TRIP' as const, version: t.edited.version, archivedAt: null })),
  ...standaloneEvents.map((e) => ({ ...e, version: e.edited.version, archivedAt: null }) as StoredEvent),
]

export const eventStore = createMockStore<EventEntry>({
  key: 'events',
  serverStore: loadedOnDemand<EventEntry>(),
  revision: 3,
  seed,
  nextId: (taken) => {
    let n = taken.size + 1
    while (taken.has(`EV-${n}`)) n += 1
    return `EV-${n}`
  },
})

export const useEvents = (): readonly EventEntry[] =>
  useSyncExternalStore(eventStore.subscribe, eventStore.list, eventStore.list)

export const activeEvents = () => eventStore.list().filter((e) => !e.archivedAt)

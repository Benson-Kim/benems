import { useSyncExternalStore } from 'react'
import { localTodayIso } from './dates'
import { createMockStore, type StoredRecord } from './mockStore'
import { loadedOnDemand } from './serverRecords'
import type { TeamMember } from './missionTypes'

export const volunteerRoles = ['Case Owner', 'Mentor', 'Tutor'] as const
export type VolunteerRole = (typeof volunteerRoles)[number]

export const volunteerStatuses = ['Active', 'On Leave', 'Inactive'] as const
export type VolunteerStatus = (typeof volunteerStatuses)[number]

export interface StoredTeamMember extends TeamMember, StoredRecord {
  roles: VolunteerRole[]
  county: string | null
  since: string | null
  onLeave: boolean
  /** Kept after an unlink while records name the member, who may then have no other account. */
  lastUserId?: string | null
}

type Seed = Omit<StoredTeamMember, 'version' | 'archivedAt' | 'graduateId' | 'userId' | 'activeUntil' | 'onLeave'> &
  Partial<Pick<StoredTeamMember, 'graduateId' | 'userId' | 'activeUntil' | 'onLeave'>>

const seed: readonly Seed[] = [
  { id: 'VOL-001', name: 'Grace Wanjiku', roles: ['Case Owner'], county: 'Kiambu', since: '2021-03-01' },
  { id: 'VOL-002', name: 'Daniel Otieno', roles: ['Case Owner'], county: 'Kisumu', since: '2022-01-17' },
  { id: 'VOL-003', name: 'Samuel Kiptoo', roles: ['Case Owner'], county: 'Uasin Gishu', since: '2022-06-06' },
  { id: 'VOL-004', name: 'Esther Mwangi', roles: ['Case Owner'], county: "Murang'a", since: '2020-09-14' },
  { id: 'VOL-005', name: 'Mary Wairimu', roles: ['Mentor'], county: 'Nairobi', since: '2023-02-04' },
  { id: 'VOL-006', name: 'James Odhiambo', roles: ['Tutor'], county: 'Kisumu', since: '2024-01-20' },
  { id: 'VOL-007', name: 'Ruth Chepkoech', roles: ['Mentor'], county: 'Uasin Gishu', since: '2023-08-05', onLeave: true },
  { id: 'VOL-008', name: 'Paul Mutiso', roles: ['Tutor'], county: 'Machakos', since: '2022-11-12', activeUntil: '2025-12-31' },
  { id: 'VOL-009', name: 'Agnes Nekesa', roles: ['Mentor'], county: 'Bungoma', since: '2024-05-11' },
  { id: 'TM-01', name: 'Margaret Ellis', roles: [], county: null, since: null, userId: 'USR-014' },
  { id: 'TM-02', name: 'David Collins', roles: [], county: null, since: null },
  { id: 'TM-03', name: 'Susan Hart', roles: [], county: null, since: null },
  { id: 'TM-04', name: 'Grace Njeri', roles: [], county: null, since: null, graduateId: 'KH-0301', userId: 'USR-022' },
  { id: 'TM-05', name: 'Faith Wanjiru', roles: [], county: null, since: null, graduateId: 'KH-0315' },
  { id: 'TM-06', name: 'Brian Otieno', roles: [], county: null, since: null, graduateId: 'KH-0322' },
  { id: 'TM-07', name: 'Mercy Achieng', roles: [], county: null, since: null, graduateId: 'KH-0333' },
  { id: 'TM-08', name: 'Kevin Mutua', roles: [], county: null, since: null, graduateId: 'KH-0340' },
  { id: 'TM-09', name: 'Peter Kamau', roles: [], county: null, since: null },
  { id: 'TM-10', name: 'Joyce Barasa', roles: [], county: null, since: null },
  { id: 'TM-11', name: 'Ruth Wambui', roles: [], county: null, since: null, activeUntil: '2026-03-31' },
]

const nextId = (taken: ReadonlySet<string>) => {
  let highest = 0
  for (const id of taken) {
    if (!id.startsWith('TM-')) continue
    const n = Number(id.slice(3))
    if (Number.isFinite(n) && n > highest) highest = n
  }
  return `TM-${String(highest + 1).padStart(2, '0')}`
}

export const teamMemberStore = createMockStore<StoredTeamMember>({
  key: 'teamMembers',
  serverStore: loadedOnDemand<StoredTeamMember>(),
  revision: 1,
  seed: seed.map((m) => ({
    graduateId: null,
    userId: null,
    activeUntil: null,
    onLeave: false,
    ...m,
    version: 1,
    archivedAt: null,
  })),
  nextId,
})

export const useTeamMembers = (): readonly StoredTeamMember[] =>
  useSyncExternalStore(teamMemberStore.subscribe, teamMemberStore.list, teamMemberStore.list)

export const currentMembers = () => teamMemberStore.list().filter((m) => !m.archivedAt)

export const memberName = (id: string) => teamMemberStore.get(id)?.name ?? 'Unknown member'

export const initialsOf = (name: string) => {
  const parts = name.trim().split(/\s+/)
  return `${parts[0]?.[0] ?? ''}${parts.length > 1 ? parts[parts.length - 1][0] : ''}`.toUpperCase()
}

export const statusOf = (m: StoredTeamMember, today: string): VolunteerStatus =>
  m.activeUntil !== null && m.activeUntil < today ? 'Inactive' : m.onLeave ? 'On Leave' : 'Active'

export const caseOwnerChoices = (keep = '', today = localTodayIso()) => {
  const names = currentMembers()
    .filter((m) => m.roles.includes('Case Owner') && statusOf(m, today) === 'Active')
    .map((m) => m.name)
  return [...new Set(keep ? [...names, keep] : names)].sort()
}

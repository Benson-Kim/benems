import type { EventQuery, MissionQuery } from './types'

/**
 * Cache keys for one sign-in. The session is part of every key, so an answer that arrives after a change of person
 * is never shown to the next one. Every part of a programme shares one revision and one readiness, so a change to
 * any of it refreshes all that is on screen.
 */
export function missionsKeys(session: number) {
  const all = ['missions-api', session] as const
  return {
    all,
    events: (query: EventQuery) => [...all, 'events', query] as const,
    event: (id: string) => [...all, 'event', id] as const,
    missions: (query: MissionQuery) => [...all, 'missions', query] as const,
    mission: (id: string) => [...all, 'mission', id] as const,
    participants: (eventId: string) => [...all, 'participants', eventId] as const,
    assignments: (eventId: string, dayId: string | null) => [...all, 'assignments', eventId, dayId] as const,
    logistics: (eventId: string) => [...all, 'logistics', eventId] as const,
    scheduleChanges: (missionId: string) => [...all, 'schedule-changes', missionId] as const,
    decisions: (missionId: string) => [...all, 'decisions', missionId] as const,
    packs: (missionId: string) => [...all, 'packs', missionId] as const,
    visits: (missionId: string) => [...all, 'visits', missionId] as const,
    visit: (id: string) => [...all, 'visit', id] as const,
    days: (retreatId: string) => [...all, 'days', retreatId] as const,
    day: (id: string) => [...all, 'day', id] as const,
    sessions: (dayId: string) => [...all, 'sessions', dayId] as const,
    session: (id: string) => [...all, 'session', id] as const,
    attendance: (dayId: string) => [...all, 'attendance', dayId] as const,
    counts: (dayId: string) => [...all, 'counts', dayId] as const,
    schools: (search: string) => ['mission-schools', session, search] as const,
    grantedPlaces: ['mission-places', session] as const,
  }
}

export type MissionsKeys = ReturnType<typeof missionsKeys>

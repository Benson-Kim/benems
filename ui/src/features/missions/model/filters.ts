import { flag, linkFilters, oneOf, recordId, text } from '@/lib/records/linkFilters'
import type { EventQuery, MissionQuery } from '../api/types'
import { EVENT_PHASES, EVENT_TYPES } from './enums'

export const eventFilters = linkFilters<EventQuery>({
  search: text,
  type: oneOf(EVENT_TYPES, ''),
  phase: oneOf(EVENT_PHASES, ''),
  archived: flag,
  parent: recordId,
})

export const missionFilters = linkFilters<MissionQuery>({
  search: text,
  phase: oneOf(EVENT_PHASES, ''),
  archived: flag,
})

export const MISSION_VIEWS = ['plan', 'team', 'visits', 'retreat', 'logistics', 'budget', 'allocations', 'approvals', 'schedule', 'packs'] as const
export type MissionView = (typeof MISSION_VIEWS)[number]

const viewOf = oneOf(MISSION_VIEWS, 'plan')
export const missionViewOf = (params: URLSearchParams): MissionView => viewOf(params.get('view'))
export const missionViewLink = (view: MissionView) => new URLSearchParams(view === 'plan' ? {} : { view })

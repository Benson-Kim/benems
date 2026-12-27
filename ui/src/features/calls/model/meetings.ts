import type { RoomKind } from '@/features/chat'
import type { CallState } from '../api/types'

export const LONGEST_TOPIC = 150
export const DAYS_AHEAD = 90

/** Only a committee chooses what kind of meeting it holds. */
export const choosesKind = (room: RoomKind) => room === 'committee'

export const isOpen = (state: CallState) => state !== 'scheduled' && state !== 'ended'

/** Times are entered on the organization's clock, which has no summer time. */
export const plannedTime = (date: string, time: string) => new Date(`${date}T${time}:00+03:00`).toISOString()

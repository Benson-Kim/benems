import { useSignedInUser } from '@/lib/session'
import type { Room } from '../api/types'

/** Whether this person is staff in a room that a donor's own people are in or can be let into. */
export const useMustMindDonors = (room: Room): boolean => useSignedInUser().role !== 'Donor partner' && room.is_open_to_donors

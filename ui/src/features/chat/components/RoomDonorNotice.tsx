import type { Room } from '../api/types'
import { useMustMindDonors } from '../hooks/useMustMindDonors'
import { DonorNotice } from './parts'

/** The same notice wherever a room is used away from its own page. */
export const RoomDonorNotice = ({ room }: Readonly<{ room: Room }>) => (useMustMindDonors(room) ? <DonorNotice /> : null)

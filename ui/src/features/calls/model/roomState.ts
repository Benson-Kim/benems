export interface RoomState {
  version: number
  isPaused: boolean
  requiredEpoch: number
}

/** What the server says about the call through the media server. Null when it is not in the form the server writes. */
export function readRoomState(text: string | undefined): RoomState | null {
  if (!text) return null
  try {
    const { version, state, required_min_mls_epoch } = JSON.parse(text) as Record<string, unknown>
    if (!Number.isSafeInteger(version) || !Number.isSafeInteger(required_min_mls_epoch) || typeof state !== 'string') return null
    return { version: version as number, isPaused: state === 'safeguarding_paused', requiredEpoch: required_min_mls_epoch as number }
  } catch {
    return null
  }
}

/** Which of its connections a person sends on now, as the server wrote it into their token. */
export function readRejoinSeq(text: string | undefined): number | null {
  if (!text) return null
  try {
    const { rejoin_seq } = JSON.parse(text) as Record<string, unknown>
    return Number.isSafeInteger(rejoin_seq) && (rejoin_seq as number) >= 0 ? (rejoin_seq as number) : null
  } catch {
    return null
  }
}

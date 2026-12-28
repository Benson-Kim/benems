export type MediaKind = 'audio' | 'video'

export interface CallPlace {
  leaf_index: number
  user_id: string
  device_id: string
}

/** What the page tells the worker that encrypts a call. Keys never come this way. */
export type ToMediaWorker =
  /** The first message. It carries the port the keys arrive on. */
  | { kind: 'open'; call_session_id: string }
  | { kind: 'begin'; rejoin_seq: number }
  | { kind: 'require'; epoch: number }
  /** While it is true no frame passes, in or out. */
  | { kind: 'silence'; is_silent: boolean }
  /** Carries the streams of one sender or receiver. */
  | { kind: 'pipe'; pipe: PipeOptions; readable: ReadableStream; writable: WritableStream }
  /** Says whose frames a receiver gets from now on. */
  | { kind: 'point'; id: number; identity: string }

export interface PipeOptions {
  id: number
  direction: 'send' | 'receive'
  media: MediaKind
}

export interface CryptoStanding {
  /** Null until the first keys arrive. */
  epoch: number | null
  /** Nothing leaves this device while it is true. */
  is_held: boolean
  /** Six bytes that are the same for everyone whose keys are the same. */
  sas: Uint8Array | null
  /** How many devices the newest keys were given to. */
  device_count: number
}

export type FromMediaWorker = { kind: 'begun'; rejoin_seq: number } | { kind: 'failed' } | ({ kind: 'standing' } & CryptoStanding)

export const identityOf = ({ user_id, device_id }: Pick<CallPlace, 'user_id' | 'device_id'>) => `${user_id}:${device_id}`

import { fromHex, join, microseconds, uint64, utf8, uuidBytes, type Bytes } from './bytes'

export type KeyEvent = 'device_enrolled' | 'device_vouched' | 'device_revoked'

export interface KeyLogEntry {
  sequence: number
  event: KeyEvent
  user_id: string
  device_id: string
  public_key_hex: string
  created_at: string
}

/** The newest entry someone has seen. It travels in every change of a room's keys, where the others compare it. */
export interface LogHead {
  sequence: number
  hash: Bytes
}

const LABEL = utf8('benems-chat-key-log-v1')
export const HEAD_BYTES = 40
export const FIRST_HEAD: LogHead = { sequence: 0, hash: new Uint8Array(32) }

export const encodeHead = (head: LogHead): Bytes => join(uint64(head.sequence), head.hash)

export function decodeHead(bytes: Uint8Array): LogHead | null {
  if (bytes.length !== HEAD_BYTES) return null
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  return { sequence: Number(view.getBigUint64(0)), hash: new Uint8Array(bytes.subarray(8)) }
}

export async function entryHash(previous: Uint8Array, entry: KeyLogEntry): Promise<Bytes> {
  const name = utf8(entry.event)
  const text = join(
    LABEL,
    uint64(entry.sequence),
    previous,
    Uint8Array.of(name.length),
    name,
    uuidBytes(entry.user_id),
    uuidBytes(entry.device_id),
    fromHex(entry.public_key_hex),
    uint64(microseconds(entry.created_at)),
  )
  return new Uint8Array(await crypto.subtle.digest('SHA-256', text))
}

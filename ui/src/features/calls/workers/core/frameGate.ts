import type { MediaKind } from '../../model/mediaProtocol'
import type { FrameCounter } from './frameCounter'
import { clearSize, type VideoFrameType } from './frames'
import type { KeyRing } from './keyRing'
import { decodeHeader, LONGEST_HEADER, open, seal, TAG_SIZE, type Bytes } from './sframe'

export interface MediaFrame {
  media: MediaKind
  type?: VideoFrameType
  data: Uint8Array
}

function together(clear: Uint8Array, rest: Uint8Array): Bytes {
  const whole = new Uint8Array(clear.length + rest.length)
  whole.set(clear)
  whole.set(rest, clear.length)
  return whole
}

/** What this device sends on one connection. Null means the frame is dropped; it never leaves unsealed. */
export function outgoing(ring: KeyRing, rejoinSeq: number, counter: FrameCounter) {
  return async ({ media, type, data }: MediaFrame): Promise<Bytes | null> => {
    const size = clearSize(media, type, data.length)
    const making = size === null ? null : ring.sendingKey(rejoinSeq)
    if (size === null || !making) return null
    const key = await making
    const ctr = counter.next()
    if (ctr === null) return null
    const clear = data.slice(0, size)
    const sealed = await seal(key, ctr, clear, data.slice(size))
    // Someone may have been taken out while this was being sealed
    return ring.sendingKey(rejoinSeq) === making ? together(clear, sealed) : null
  }
}

/** What arrives from others. Null means the frame is dropped: it is not from who it should be, or not whole, or not new. */
export function incoming(ring: KeyRing) {
  const latest = new Map<string, number>()
  return async (identity: string, { media, type, data }: MediaFrame): Promise<Bytes | null> => {
    const size = clearSize(media, type, data.length)
    if (size === null) return null
    const clear = data.slice(0, size)
    const sealed = data.slice(size)
    const header = decodeHeader(sealed.subarray(0, LONGEST_HEADER))
    if (!header || sealed.length < header.size + TAG_SIZE) return null
    const from = ring.find(header.kid)
    if (!from || from.identity !== identity) return null
    // Frames of a connection this person has left behind could only be played back by somebody else
    if (from.rejoinSeq < (latest.get(identity) ?? 0) || !from.window.isNew(header.ctr)) return null
    const plain = await open(await from.key, header, clear, sealed).catch(() => null)
    if (!plain || !from.window.take(header.ctr)) return null
    latest.set(identity, Math.max(from.rejoinSeq, latest.get(identity) ?? 0))
    return together(clear, plain)
  }
}

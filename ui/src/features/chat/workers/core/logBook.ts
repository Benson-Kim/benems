import { fromBase64, fromHex, fromUtf8, sameBytes, toHex, utf8, uuidBytes, uuidOf } from '../../model/bytes'
import { entryHash, FIRST_HEAD, type KeyLogEntry, type LogHead } from '../../model/keyLog'
import type { DeviceKey, KeyLogPart } from '../../model/workerProtocol'
import { ChatProblem, FORKED } from './problem'
import type { SealedShelf } from './sealing'

const NAME = 'key-log'

interface Stored {
  /** The hash of entry n is at n - 1. */
  hashes: string[]
  devices: DeviceKey[]
  forked: boolean
}

export interface LogBook {
  head(): LogHead
  isForked(): boolean
  /** `askedAfter` is the last entry this copy had. The server showed it once, so its log cannot end before that. */
  follow(part: KeyLogPart, askedAfter: number): Promise<void>
  /** Reads the log from its first entry again, and believes whatever it says now. */
  startAgain(): Promise<void>
  /** `later` when this copy ends before the head it was shown, so the two cannot be compared yet. */
  compare(head: LogHead): Promise<'same' | 'later' | 'forked'>
  device(id: string): DeviceKey | undefined
  devicesOf(userId: string): DeviceKey[]
}

/** This device's own copy of the public log of keys. It believes no key the log does not name. */
export async function openLogBook(shelf: SealedShelf): Promise<LogBook> {
  // A damaged copy is fetched again from the start. What was seen of each person is kept apart from it.
  const saved = await shelf.read(NAME).catch(() => null)
  const stored: Stored = saved ? (JSON.parse(fromUtf8(saved)) as Stored) : { hashes: [], devices: [], forked: false }
  let hashes = stored.hashes
  let devices = new Map(stored.devices.map((device) => [device.device_id, device]))
  let forked = stored.forked

  const save = () => shelf.write(new Map([[NAME, utf8(JSON.stringify({ hashes, devices: [...devices.values()], forked } satisfies Stored))]]))
  const head = (): LogHead => (hashes.length === 0 ? FIRST_HEAD : { sequence: hashes.length, hash: fromHex(hashes[hashes.length - 1]) })

  async function fork(): Promise<never> {
    forked = true
    await save()
    throw new ChatProblem('forked_log', FORKED)
  }

  function apply(known: Map<string, DeviceKey>, entry: KeyLogEntry): boolean {
    const device = known.get(entry.device_id)
    if (entry.event === 'device_enrolled') {
      if (device) return false
      known.set(entry.device_id, { user_id: entry.user_id, device_id: entry.device_id, public_key_hex: entry.public_key_hex, revoked: false })
      return true
    }
    if (!device || device.user_id !== entry.user_id || device.public_key_hex !== entry.public_key_hex || device.revoked) return false
    if (entry.event === 'device_revoked') known.set(entry.device_id, { ...device, revoked: true })
    return true
  }

  async function follow(part: KeyLogPart, askedAfter: number): Promise<void> {
    if (part.head_sequence < askedAfter) await fork()
    const next = [...hashes]
    const known = new Map(devices)
    let previous = head().hash
    for (const entry of part.items) {
      if (entry.sequence <= next.length) {
        if (next[entry.sequence - 1] !== toHex(fromBase64(entry.entry_hash))) await fork()
        continue
      }
      const hash = await entryHash(previous, entry)
      const fits = entry.sequence === next.length + 1 && sameBytes(hash, fromBase64(entry.entry_hash))
      if (!fits || !apply(known, entry)) await fork()
      next.push(toHex(hash))
      previous = hash
    }
    const claimed = part.head_sequence
    if (claimed > 0 && claimed <= next.length && next[claimed - 1] !== toHex(fromBase64(part.head_hash))) await fork()
    hashes = next
    devices = known
    await save()
  }

  return {
    head,
    isForked: () => forked,
    follow,
    startAgain: async () => {
      hashes = []
      devices = new Map()
      forked = false
      await save()
    },
    compare: async (shown) => {
      if (shown.sequence > hashes.length) return 'later'
      const own = shown.sequence === 0 ? FIRST_HEAD.hash : fromHex(hashes[shown.sequence - 1])
      if (sameBytes(own, shown.hash)) return 'same'
      forked = true
      await save()
      return 'forked'
    },
    device: (id) => devices.get(id),
    devicesOf: (userId) => [...devices.values()].filter((device) => device.user_id === userId && !device.revoked),
  }
}

export const deviceName = (userId: string, deviceId: string) => {
  const name = new Uint8Array(32)
  name.set(uuidBytes(userId))
  name.set(uuidBytes(deviceId), 16)
  return name
}

export const readDeviceName = (name: Uint8Array): { user_id: string; device_id: string } | null =>
  name.length === 32 ? { user_id: uuidOf(name.subarray(0, 16)), device_id: uuidOf(name.subarray(16)) } : null

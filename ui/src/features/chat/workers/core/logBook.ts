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
  /** Devices a log this copy read before had as removed. A log that is read again cannot bring them back. */
  removed?: DeviceKey[]
  forked: boolean
}

export interface LogBook {
  head(): LogHead
  isForked(): boolean
  /** `askedAfter` is the last entry this copy had. The server showed it once, so its log cannot end before that. */
  follow(part: KeyLogPart, askedAfter: number): Promise<void>
  /** Reads the log from its first entry again, and believes what it says now, except that a removed device is back in use. */
  startAgain(): Promise<void>
  /** `later` when this copy ends before that head, so the two cannot be compared yet. Reading on never turns `other` into `same`. */
  compare(head: LogHead): 'same' | 'later' | 'other'
  /**
   * Stops everything on this device. Only for a head the server checked itself, because then it is the server that
   * shows two lists. Anybody can put any head into something the server cannot read.
   */
  distrust(): Promise<never>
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
  let removed = new Map(stored.removed?.map((device) => [device.device_id, device]))
  let forked = stored.forked

  const save = () => shelf.write(new Map([[NAME, utf8(JSON.stringify({ hashes, devices: [...devices.values()], removed: [...removed.values()], forked } satisfies Stored))]]))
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

  const device = (id: string): DeviceKey | undefined => {
    const known = devices.get(id) ?? removed.get(id)
    return known && removed.has(id) ? { ...known, revoked: true } : known
  }

  return {
    head,
    isForked: () => forked,
    follow,
    startAgain: async () => {
      hashes = []
      removed = new Map([...removed, ...[...devices].filter(([, device]) => device.revoked)])
      devices = new Map()
      forked = false
      await save()
    },
    compare: (shown) => {
      if (shown.sequence > hashes.length) return 'later'
      const own = shown.sequence === 0 ? FIRST_HEAD.hash : fromHex(hashes[shown.sequence - 1])
      return sameBytes(own, shown.hash) ? 'same' : 'other'
    },
    distrust: fork,
    device,
    devicesOf: (userId) => [...devices.values()].filter((one) => one.user_id === userId && !device(one.device_id)?.revoked),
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

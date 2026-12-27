import { fromHex, fromUtf8, join, utf8, uuidBytes, type Bytes } from '../../model/bytes'
import type { DeviceKey, PersonKeys } from '../../model/workerProtocol'
import type { LogBook } from './logBook'
import { ChatProblem } from './problem'
import type { SealedShelf } from './sealing'

const LABEL = utf8('benems-chat-safety-number-v1')
const DIGITS = 30
const GROUP = 5

export interface Seen {
  /** Device and key of everything this person was known to use. */
  keys: string[]
  verified: boolean
}

const nameOf = (userId: string) => `trust:${userId}`
const keyOf = (device: DeviceKey) => `${device.device_id}:${device.public_key_hex}`

async function digits(userId: string, devices: DeviceKey[]): Promise<string> {
  const keys = devices.map((device) => join(uuidBytes(device.device_id), fromHex(device.public_key_hex)))
  keys.sort(byBytes)
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-512', join(LABEL, uuidBytes(userId), ...keys)))
  const view = new DataView(digest.buffer)
  let text = ''
  for (let at = 0; text.length < DIGITS; at += 8) text += (view.getBigUint64(at) % 100_000n).toString().padStart(GROUP, '0')
  return text
}

function byBytes(a: Bytes, b: Bytes): number {
  for (let at = 0; at < a.length; at += 1) if (a[at] !== b[at]) return a[at] - b[at]
  return 0
}

export interface Trust {
  /** Twelve groups of digits both people see alike, to compare over a call or face to face. */
  safetyNumber(ownId: string, otherId: string): Promise<string[]>
  look(userIds: readonly string[]): Promise<PersonKeys[]>
  /** `compared` is the number that was on screen. Keys that came since then were compared by nobody. */
  accept(ownId: string, userId: string, compared: readonly string[] | null): Promise<void>
  all(): Promise<[string, Seen][]>
  put(entries: readonly [string, Seen][]): Promise<void>
}

export function trustIn(shelf: SealedShelf, book: LogBook): Trust {
  const read = async (userId: string): Promise<Seen | null> => {
    const stored = await shelf.read(nameOf(userId))
    return stored ? (JSON.parse(fromUtf8(stored)) as Seen) : null
  }
  const put = (entries: readonly [string, Seen][]) =>
    shelf.write(new Map(entries.map(([userId, seen]) => [nameOf(userId), utf8(JSON.stringify(seen))])))

  const safetyNumber = async (ownId: string, otherId: string) => {
    const both = await Promise.all([ownId, otherId].map((id) => digits(id, book.devicesOf(id))))
    return (both.sort().join('').match(/\d{5}/g) ?? []) as string[]
  }

  return {
    put,
    safetyNumber,
    look: (userIds) =>
      Promise.all(
        userIds.map(async (userId): Promise<PersonKeys> => {
          const keys = book.devicesOf(userId).map(keyOf)
          const seen = await read(userId)
          if (keys.length === 0) return { user_id: userId, standing: 'none', verified: false, must_accept: false }
          if (!seen) {
            // The first keys are taken as they are. Comparing safety numbers is what proves them.
            await put([[userId, { keys, verified: false }]])
            return { user_id: userId, standing: 'same', verified: false, must_accept: false }
          }
          const changed = keys.some((key) => !seen.keys.includes(key))
          return { user_id: userId, standing: changed ? 'changed' : 'same', verified: seen.verified && !changed, must_accept: seen.verified && changed }
        }),
      ),
    accept: async (ownId, userId, compared) => {
      const keys = book.devicesOf(userId).map(keyOf)
      if (compared && compared.join() !== (await safetyNumber(ownId, userId)).join()) {
        throw new ChatProblem('stale', 'A device was added or removed while you compared. Compare the new numbers.')
      }
      await put([[userId, { keys, verified: compared !== null }]])
    },
    all: async () => {
      const names = await shelf.names('trust:')
      const ids = names.map((name) => name.slice('trust:'.length))
      const seen = await Promise.all(ids.map(read))
      return ids.flatMap((id, at): [string, Seen][] => (seen[at] ? [[id, seen[at]]] : []))
    },
  }
}

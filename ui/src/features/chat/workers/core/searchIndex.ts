import { fromUtf8, toHex, utf8 } from '../../model/bytes'
import type { SealedShelf } from './sealing'

const SHARDS = 16
const MOST_WORDS = 400
const SHORTEST_PREFIX = 2
const LONGEST_PREFIX = 12

/** Which message holds a word: its room and place. */
type Place = string
type Shard = Record<string, Place[]>

const shardName = (at: number) => `search:${at.toString(16)}`

export const wordsOf = (text: string): string[] => [
  ...new Set(
    text
      .normalize('NFKD')
      .replace(/\p{M}/gu, '')
      .toLowerCase()
      .match(/[\p{L}\p{N}]+/gu) ?? [],
  ),
]

/** Long words are filed under their first letters only. Whoever asks compares the rest with the message. */
const beginningOf = (word: string, size = LONGEST_PREFIX) => Array.from(word).slice(0, size).join('')

/** A word is found by its beginning too, so each beginning is filed as well. */
function filed(word: string): string[] {
  const beginnings = [beginningOf(word)]
  for (let size = SHORTEST_PREFIX; size < Array.from(beginnings[0]).length; size += 1) beginnings.push(beginningOf(word, size))
  return beginnings
}

export interface SearchIndex {
  add(messages: readonly { place: Place; text: string }[]): Promise<void>
  find(text: string): Promise<Place[]>
}

/** Finds words in messages this device can read. The words are filed under keyed digests, and each file is sealed. */
export function searchIndex(shelf: SealedShelf, key: CryptoKey): SearchIndex {
  const digest = async (word: string) => toHex(new Uint8Array(await crypto.subtle.sign('HMAC', key, utf8(word))).subarray(0, 12))
  const shardOf = (token: string) => Number.parseInt(token[0], 16) % SHARDS

  async function read(at: number): Promise<Shard> {
    const stored = await shelf.read(shardName(at)).catch(() => null)
    return stored ? (JSON.parse(fromUtf8(stored)) as Shard) : {}
  }

  return {
    add: async (messages) => {
      const fresh = new Map<number, [string, Place][]>()
      for (const { place, text } of messages) {
        const tokens = new Set(wordsOf(text).slice(0, MOST_WORDS).flatMap(filed))
        for (const token of await Promise.all(Array.from(tokens, digest))) {
          const at = shardOf(token)
          fresh.set(at, [...(fresh.get(at) ?? []), [token, place]])
        }
      }
      const changed = await Promise.all(
        Array.from(fresh, async ([at, entries]): Promise<[string, Uint8Array]> => {
          const shard = await read(at)
          for (const [token, place] of entries) {
            const places = (shard[token] ??= [])
            if (!places.includes(place)) places.push(place)
          }
          return [shardName(at), utf8(JSON.stringify(shard))]
        }),
      )
      if (changed.length > 0) await shelf.write(new Map(changed))
    },
    find: async (text) => {
      const words = wordsOf(text)
      if (words.length === 0) return []
      const found = await Promise.all(
        words.map(async (word) => {
          const token = await digest(beginningOf(word))
          return (await read(shardOf(token)))[token] ?? []
        }),
      )
      return found.reduce((left, right) => left.filter((place) => right.includes(place)))
    },
  }
}

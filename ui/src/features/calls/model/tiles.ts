import type { MediaPerson, Stream } from '../api/media'
import type { Call, CallPerson } from '../api/types'
import { identityOf } from './mediaProtocol'
import { leadsCall, personName } from './words'

export interface Tile {
  id: string
  name: string
  stream: Stream | null
  isScreen: boolean
  isSpeaking: boolean
  isMuted: boolean
  hasPoorLine: boolean
}

export const MOST_TILES = 24

/** The order depends on nothing that changes from one second to the next, so tiles do not jump about while people talk. */
const rank = (person: CallPerson | undefined, isLocal: boolean) => {
  if (!person) return 4
  if (leadsCall(person)) return 0
  if (person.is_on_stage) return 1
  return isLocal ? 2 : 3
}

/** Screens first, then everyone who is connected, with their picture when there is one. */
export function tilesOf(call: Pick<Call, 'people'>, present: readonly MediaPerson[], streams: readonly Stream[]): Tile[] {
  const known = new Map(call.people.map((person) => [identityOf(person), person]))
  const nameOf = (one: { identity: string; isLocal: boolean }) => {
    if (one.isLocal) return 'You'
    const person = known.get(one.identity)
    return person ? personName(person) : 'Someone'
  }
  const people = present
    .map((one) => ({ one, order: rank(known.get(one.identity), one.isLocal) }))
    .sort((a, b) => a.order - b.order || nameOf(a.one).localeCompare(nameOf(b.one)))
    .map(({ one }): Tile => ({
      id: one.identity,
      name: nameOf(one),
      stream: streams.find((stream) => stream.identity === one.identity && stream.source === 'camera') ?? null,
      isScreen: false,
      isSpeaking: one.isSpeaking,
      isMuted: one.isMuted,
      hasPoorLine: one.quality === 'poor' || one.quality === 'lost',
    }))
  const screens = streams
    .filter((stream) => stream.source === 'screen')
    .map((stream): Tile => ({ id: stream.id, name: stream.isLocal ? 'Your screen' : `${nameOf(stream)}’s screen`, stream, isScreen: true, isSpeaking: false, isMuted: false, hasPoorLine: false }))
  return [...screens, ...people]
}

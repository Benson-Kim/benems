import { fromUtf8, utf8 } from '../../model/bytes'
import type { SentFile } from '../../model/franking'
import type { Envelope, RoomNote } from '../../model/workerProtocol'
import type { SealedShelf } from './sealing'

/** What this device keeps of a message. The server's copy opens once, so this one is the only one it can read again. */
export interface KeptMessage {
  id: string
  seq: number
  room_id: string
  epoch: number
  sender_user_id: string
  sender_device_id: string
  sent_at: string
  text: string
  attachments: SentFile[]
  franking_key: string
  refused: string | null
}

/** One for every change of keys this device went along with, also when nobody came or left. */
interface KeptNote extends RoomNote {
  /** Of the change, or null for a mark this device made itself. */
  id: string | null
}

export interface Member {
  user_id: string
  device_id: string
}

type Changes = Map<string, Uint8Array | null>

const PARTS = 1_000_000
const WHOLE = 12

/** Places are whole numbers from the server. What only this device still has stands between two of them. */
function placeName(seq: number): string {
  const [whole, part] = seq.toFixed(6).split('.')
  return Number(part) === 0 ? whole.padStart(WHOLE, '0') : `${whole.padStart(WHOLE, '0')}.${part}`
}

const messagesOf = (roomId: string) => `message:${roomId}:`
const notesOf = (roomId: string) => `note:${roomId}:`
const membersName = (roomId: string) => `members:${roomId}`
export const messageName = (roomId: string, seq: number) => `${messagesOf(roomId)}${placeName(seq)}`
const noteName = (roomId: string, seq: number) => `${notesOf(roomId)}${placeName(seq)}`
export const seqIn = (name: string) => Number(name.split(':')[2])

export const keep = (message: KeptMessage) => utf8(JSON.stringify(message))
export const readKept = (bytes: Uint8Array) => JSON.parse(fromUtf8(bytes)) as KeptMessage

const isEmpty = (note: RoomNote) => !note.restored && [note.joined, note.left, note.added_device, note.removed_device].every((list) => list.length === 0)

/** Whoever has no other device in the group came or left altogether. */
function sorted(changed: readonly Member[], others: readonly Member[]): { people: string[]; devices: string[] } {
  const ids = [...new Set(changed.map((one) => one.user_id))]
  const isElsewhere = (id: string) => others.some((one) => one.user_id === id)
  return { people: ids.filter((id) => !isElsewhere(id)), devices: ids.filter(isElsewhere) }
}

const without = (members: readonly Member[], others: readonly Member[]) => members.filter((one) => !others.some((other) => other.device_id === one.device_id))

export type Timeline = ReturnType<typeof timeline>

/** What happened in a room, in order: its messages, and marks for who came and left. */
export function timeline(shelf: SealedShelf) {
  const readNote = async (name: string): Promise<KeptNote | null> => {
    const stored = await shelf.read(name).catch(() => null)
    return stored && (JSON.parse(fromUtf8(stored)) as KeptNote)
  }

  async function knownId(roomId: string, seq: number): Promise<string | null> {
    const stored = await shelf.read(messageName(roomId, seq)).catch(() => null)
    if (stored) return readKept(stored).id
    return (await readNote(noteName(roomId, seq)))?.id ?? null
  }

  return {
    membersOf: async (roomId: string): Promise<Member[] | null> => {
      const stored = await shelf.read(membersName(roomId)).catch(() => null)
      return stored && (JSON.parse(fromUtf8(stored)) as Member[])
    },

    putMembers: (changes: Changes, roomId: string, members: readonly Member[]) => void changes.set(membersName(roomId), utf8(JSON.stringify(members))),

    /** Marks what a change of keys did. A device that sees the group for the first time has nothing to hold it against. */
    putNote: (changes: Changes, envelope: Envelope, before: readonly Member[] | null, after: readonly Member[]) => {
      const came = sorted(before ? without(after, before) : [], before ?? [])
      const left = sorted(before ? without(before, after) : [], after)
      const note: KeptNote = {
        id: envelope.id,
        seq: envelope.seq,
        at: envelope.created_at,
        joined: came.people,
        added_device: came.devices,
        left: left.people,
        removed_device: left.devices,
        restored: false,
      }
      changes.set(noteName(envelope.room_id, envelope.seq), utf8(JSON.stringify(note)))
    },

    /** Those between two places, the first included and the last not. */
    notes: async (roomId: string, from: number, before: number | null): Promise<RoomNote[]> => {
      const names = (await shelf.names(notesOf(roomId))).filter((name) => seqIn(name) >= from && (before === null || seqIn(name) < before))
      const found = await Promise.all(names.map(readNote))
      return found.filter((note) => note !== null && !isEmpty(note)).map((note) => shownNote(note as KeptNote))
    },

    /** The newest of these that this device has as well. */
    lastShared: async (roomId: string, items: readonly Envelope[]): Promise<Envelope | null> => {
      for (const item of [...items].sort((a, b) => b.seq - a.seq)) if ((await knownId(roomId, item.seq)) === item.id) return item
      return null
    },

    /**
     * Makes room for what the server numbers anew after `seq`. What this device has from there on is kept in front of
     * it, so following a server that was put back loses nothing here. The answer holds the messages at their new places, and
     * says whether a change of keys is among what the server lost.
     */
    setAside: async (changes: Changes, roomId: string, seq: number, now: Date): Promise<{ messages: KeptMessage[]; lostKeys: boolean }> => {
      const names = [...(await shelf.names(messagesOf(roomId))), ...(await shelf.names(notesOf(roomId)))]
      const later = names.filter((name) => seqIn(name) > seq).sort((a, b) => seqIn(a) - seqIn(b))
      const messages: KeptMessage[] = []
      let lostKeys = false
      const placeOf = (at: number) => seq + (at + 1) / PARTS
      for (const [at, name] of later.entries()) {
        const place = placeOf(at)
        if (name.startsWith('note:')) {
          const note = await readNote(name)
          lostKeys ||= Number.isInteger(seqIn(name))
          if (note) changes.set(noteName(roomId, place), utf8(JSON.stringify({ ...note, seq: place })))
        } else {
          const stored = await shelf.read(name).catch(() => null)
          if (stored) {
            const message = { ...readKept(stored), seq: place }
            messages.push(message)
            changes.set(messageName(roomId, place), keep(message))
          }
        }
      }
      for (const name of later) if (!changes.has(name)) changes.set(name, null)
      const end = placeOf(later.length)
      const mark: KeptNote = { id: null, seq: end, at: now.toISOString(), joined: [], left: [], added_device: [], removed_device: [], restored: true }
      changes.set(noteName(roomId, end), utf8(JSON.stringify(mark)))
      return { messages, lostKeys }
    },
  }
}

const shownNote = ({ seq, at, joined, left, added_device, removed_device, restored }: KeptNote): RoomNote => ({ seq, at, joined, left, added_device, removed_device, restored })

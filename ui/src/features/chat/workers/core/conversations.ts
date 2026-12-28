import { clientStateDecoder, clientStateEncoder, decode, encode, type ClientState } from 'ts-mls'
import { fromBase64, fromUtf8, join, sameBytes, sameSecret, toBase64, toHex, uint32, utf8, uuidBytes, type Bytes } from '../../model/bytes'
import { canonicalPayload, commitment, packMessage, unpackMessage, type MessagePayload, type SentFile } from '../../model/franking'
import type { LogHead } from '../../model/keyLog'
import type { Asked, Change, Envelope, MessagePage, MessageProof, NewMember, OutgoingMessage, RoomProblem, RoomStanding, ShownMessage, Taken } from '../../model/workerProtocol'
import { deviceOfPackage, headOf, membersOf, placesOf, readKeyPackage, type Groups, type Own } from './groups'
import type { LogBook } from './logBook'
import { ChatProblem, FORKED } from './problem'
import type { SearchIndex } from './searchIndex'
import { BrokenSeal, type SealedShelf } from './sealing'
import { keep, messageName, readKept, seqIn, timeline, type KeptMessage, type Member } from './timeline'
import type { Trust } from './trust'

interface Room {
  state: ClientState
  /** The last envelope taken in. */
  seq: number
  last_id: string | null
  /** Set when what is stored no longer fits what the server has. Nothing is sent until the device joins again. */
  halted: boolean
}

interface Pending {
  id: string
  state: ClientState
}

const roomName = (roomId: string) => `room:${roomId}`
/** Kept when the room's keys go, so a room never changes to another group behind somebody's back. */
const groupName = (roomId: string) => `group:${roomId}`
const pendingName = (roomId: string) => `pending:${roomId}`
const unsentName = (roomId: string, id: string) => `unsent:${roomId}:${id}`

function pack(header: object, state: ClientState): Bytes {
  const text = utf8(JSON.stringify(header))
  return join(uint32(text.length), text, encode(clientStateEncoder, state))
}

function unpack(bytes: Bytes): { header: unknown; state: ClientState } {
  const size = new DataView(bytes.buffer).getUint32(0)
  const state = decode(clientStateDecoder, bytes.slice(4 + size))
  if (!state) throw new BrokenSeal()
  return { header: JSON.parse(fromUtf8(bytes.subarray(4, 4 + size))), state }
}

export const shown = (message: KeptMessage): ShownMessage => ({
  id: message.id,
  seq: message.seq,
  room_id: message.room_id,
  sender_user_id: message.sender_user_id,
  sender_device_id: message.sender_device_id,
  sent_at: message.sent_at,
  text: message.text,
  files: message.attachments.map((file) => file.attachment_id),
  refused: message.refused,
})

const sameIds = (a: readonly string[], b: readonly string[]) => a.length === b.length && [...a].sort().join() === [...b].sort().join()
const epochOf = (state: ClientState) => Number(state.groupContext.epoch)
const namedIn = (state: ClientState): Member[] => membersOf(state).filter((member) => member !== null)

export interface Tools {
  shelf: SealedShelf
  groups: Groups
  book: LogBook
  index: SearchIndex
  own: Own
  trust: Trust
  /** Waits its turn before a message is opened. */
  pace: () => Promise<void>
}

/** The room as the page shows it, held against what the room's own state says. */
type Audience = Pick<Asked<'write'>, 'room_id' | 'server_epoch' | 'people' | 'is_direct'>

export type Conversations = ReturnType<typeof conversations>

export function conversations({ shelf, groups, book, index, own, trust, pace }: Tools) {
  const past = timeline(shelf)
  /** Rooms read to their end since this worker started. A store put back to an earlier day shows itself while reading. */
  const caughtUp = new Set<string>()

  async function load(roomId: string): Promise<Room | null> {
    const stored = await shelf.read(roomName(roomId))
    if (!stored) return null
    const { header, state } = unpack(stored)
    return { ...(header as Omit<Room, 'state'>), state }
  }

  async function loadPending(roomId: string): Promise<Pending | null> {
    const stored = await shelf.read(pendingName(roomId))
    if (!stored) return null
    const { header, state } = unpack(stored)
    return { ...(header as Omit<Pending, 'state'>), state }
  }

  const written = (room: Room) => pack({ seq: room.seq, last_id: room.last_id, halted: room.halted }, room.state)

  /** A room has one group for good. What to write down about it is the answer. */
  async function sameGroup(roomId: string, state: ClientState): Promise<[string, Uint8Array]> {
    const { groupId } = state.groupContext
    const known = await shelf.read(groupName(roomId)).catch(() => null)
    if (known && !sameBytes(known, groupId)) throw new ChatProblem('other_group', 'The server offered another conversation in place of this one. Do not write here, and tell KenyaHELP by phone.')
    return [groupName(roomId), groupId]
  }

  /** The room as it may be used for sending. */
  async function usable(roomId: string): Promise<Room> {
    const room = await load(roomId).catch((error: unknown) => {
      if (error instanceof BrokenSeal) throw new ChatProblem('halted', 'What this device kept of the conversation is damaged.')
      throw error
    })
    if (!room) throw new ChatProblem('not_in_room', 'This device is not part of the conversation yet.')
    if (room.halted) throw new ChatProblem('halted', 'This device has to join the conversation again first.')
    if (book.isForked()) throw new ChatProblem('forked_log', FORKED)
    return room
  }

  /** The room as it may be used for anything its members can read or hear. */
  async function readyFor({ room_id: roomId, server_epoch: serverEpoch, people, is_direct: isDirect }: Audience): Promise<Room> {
    const room = await usable(roomId)
    if (!caughtUp.has(roomId) || epochOf(room.state) !== serverEpoch) {
      throw new ChatProblem('stale', 'This device has to read the conversation to its end first.')
    }
    refuseStrangers(room.state, people, isDirect)
    await refuseChangedKeys(room.state)
    return room
  }

  /** The server says who is in a room, but only the group's own state says who can read it. */
  function refuseStrangers(state: ClientState, people: readonly string[], isDirect: boolean): void {
    const members = membersOf(state)
    if (isDirect && new Set(members.map((member) => member?.user_id)).size > 2) {
      throw new ChatProblem('stranger', 'More than two people could read this conversation between two. Nothing was sent. Tell KenyaHELP by phone.')
    }
    for (const member of members) {
      const isKnown = member !== null && (member.user_id === own.userId || people.includes(member.user_id))
      if (!isKnown) throw new ChatProblem('stranger', 'Someone who is not listed here could read this. Nothing was sent. Tell KenyaHELP by phone.')
      const device = book.device(member.device_id)
      if (!device) throw new ChatProblem('stranger', 'A device that is not in the list of device keys could read this. Nothing was sent. Tell KenyaHELP by phone.')
      if (device.revoked) throw new ChatProblem('stranger', 'A device that was removed could still read this. Nothing was sent. Try again in a moment. If this stays, tell KenyaHELP by phone.')
    }
  }

  async function refuseChangedKeys(state: ClientState): Promise<void> {
    const people = await trust.look([...new Set(namedIn(state).map((member) => member.user_id))])
    if (people.some((person) => person.must_accept)) {
      throw new ChatProblem('keys_changed', 'Someone you compared numbers with has a new device. Nothing was sent. Compare the new numbers or accept the device first.')
    }
  }

  const answer = (roomId: string, prepared: { state: ClientState; wire: Bytes; groupInfo: Bytes; welcome: Bytes | null }) => {
    const id = crypto.randomUUID()
    const change: Change = {
      id,
      wire: toBase64(prepared.wire),
      group_info: toBase64(prepared.groupInfo),
      welcome: prepared.welcome && toBase64(prepared.welcome),
    }
    return shelf.write(new Map([[pendingName(roomId), pack({ id }, prepared.state)]])).then(() => change)
  }

  async function open(envelope: Envelope, room: Room): Promise<{ state: ClientState; message: KeptMessage }> {
    const refuse = (state: ClientState, refused: string) => ({ state, message: { ...outside(envelope), refused } })
    await pace()
    const received = await groups.receive(room.state, fromBase64(envelope.wire)).catch(() => null)
    if (received?.kind !== 'message') return refuse(room.state, 'This message could not be opened.')
    const { state, plaintext, bound, sender } = received
    const forged = refuse(state, 'This message is not what its sender wrote.')
    if (sender?.user_id !== envelope.sender_user_id || sender.device_id !== envelope.sender_device_id) return forged
    const unpacked = unpackMessage(plaintext)
    if (!unpacked || envelope.commitment === null) return forged
    const { payload, frankingKey, written: text } = unpacked
    const expected = await commitment(frankingKey, text)
    const holds =
      sameSecret(expected, fromBase64(envelope.commitment)) &&
      sameBytes(bound, join(uuidBytes(envelope.id), expected)) &&
      payload.sender_user_id === sender.user_id &&
      payload.sender_device_id === sender.device_id &&
      payload.room_id === envelope.room_id &&
      payload.epoch === envelope.epoch &&
      sameIds(payload.attachments.map((file) => file.attachment_id), envelope.attachment_ids)
    if (!holds) return forged
    return { state, message: { ...outside(envelope), text: payload.text, attachments: payload.attachments, franking_key: toBase64(frankingKey) } }
  }

  /** Holds the key log the others saw against this device's own copy. The server could have shown each of them another. */
  const compare = (head: LogHead | null) => (head ? book.compare(head) : 'other')

  /** A device that joins skips the change it came with, so it compares what that change left in the group. */
  function compareKnown(state: ClientState): 'same' | 'other' {
    const standing = compare(headOf(state))
    if (standing === 'later') throw new ChatProblem('needs_log', 'The key log is not read to its end yet.')
    return standing
  }

  /** Takes in a change of keys. A string says why it cannot be done. */
  async function follow(envelope: Envelope, state: ClientState): Promise<ClientState | RoomProblem | 'other_log'> {
    let received
    try {
      received = await groups.receive(state, fromBase64(envelope.wire))
    } catch {
      return groups.missedDevice() ? 'needs_log' : 'behind'
    }
    if (received.kind !== 'state') return 'behind'
    if (received.removed) return 'removed'
    const standing = compare(received.head)
    return standing === 'same' ? received.state : standing === 'later' ? 'needs_log' : 'other_log'
  }

  async function take({ room_id: roomId, asked_after: askedAfter, items, is_all: isAll }: Asked<'take'>): Promise<Taken> {
    const nothing = (problem: RoomProblem): Taken => ({ last_seq: 0, epoch: 0, messages: [], problem })
    const room = await load(roomId).catch((error: unknown) => {
      if (error instanceof BrokenSeal) return 'broken' as const
      throw error
    })
    if (room === 'broken') return nothing('rolled_back')
    if (!room) return takeRejoin({ room_id: roomId, asked_after: askedAfter, items, is_all: isAll })
    const pending = await loadPending(roomId).catch(() => null)
    const changes = new Map<string, Uint8Array | null>()
    const messages: KeptMessage[] = []
    let members = await past.membersOf(roomId)
    let problem: RoomProblem | 'other_log' | null = null
    let isWhole = isAll

    for (const envelope of [...items].sort((a, b) => a.seq - b.seq)) {
      if (envelope.seq === room.seq && room.last_id !== null && envelope.id !== room.last_id) {
        problem = 'restored'
        break
      }
      if (envelope.seq <= room.seq) continue
      if (room.seq > 0 && envelope.seq > room.seq + 1) {
        isWhole = false
        // Asked for what comes next and still given something later: the rest is gone from the server
        if (askedAfter !== null && askedAfter <= room.seq) problem = 'behind'
        break
      }
      const epoch = epochOf(room.state)
      if (pending && envelope.id === pending.id) {
        room.state = pending.state
        room.halted = false
        changes.set(pendingName(roomId), null)
      } else if (room.halted) {
        problem = 'rolled_back'
        break
      } else if (envelope.epoch < epoch) {
        // From before this device joined
      } else if (envelope.epoch > epoch) {
        problem = 'behind'
      } else if (envelope.sender_device_id === own.deviceId) {
        const unsent = envelope.kind === 'application' ? await shelf.read(unsentName(roomId, envelope.id)) : null
        // This device sent something its own store knows nothing about, so the store is older than the device
        if (!unsent) problem = 'rolled_back'
        else {
          messages.push({ ...readKept(unsent), seq: envelope.seq, sent_at: envelope.created_at })
          changes.set(unsentName(roomId, envelope.id), null)
        }
      } else if (envelope.kind === 'commit') {
        const next = await follow(envelope, room.state)
        if (typeof next === 'string') problem = next
        else room.state = next
      } else {
        const opened = await open(envelope, room)
        room.state = opened.state
        messages.push(opened.message)
      }
      if (problem !== null) break
      room.seq = envelope.seq
      room.last_id = envelope.id
      // The change this device came in with counts too, though it could not follow that one itself
      if (envelope.kind === 'commit' && envelope.epoch + 1 === epochOf(room.state)) {
        const after = namedIn(room.state)
        past.putNote(changes, envelope, members, after)
        past.putMembers(changes, roomId, after)
        members = after
      }
    }

    if (problem === 'removed') {
      changes.set(roomName(roomId), null)
      changes.set(pendingName(roomId), null)
    } else {
      room.halted = room.halted || problem === 'behind' || problem === 'rolled_back'
      changes.set(roomName(roomId), written(room))
    }
    for (const message of messages) changes.set(messageName(roomId, message.seq), keep(message))
    await shelf.write(changes)
    await file(messages)
    // The server takes no change that names a log it did not show
    if (problem === 'other_log') return book.distrust()
    if (isWhole && problem === null) caughtUp.add(roomId)
    return { last_seq: room.seq, epoch: epochOf(room.state), messages: messages.map(shown), problem }
  }

  /** A device whose room is gone from its store finds the change it joined with again. */
  async function takeRejoin(asked: Asked<'take'>): Promise<Taken> {
    const { room_id: roomId, items } = asked
    const pending = await loadPending(roomId).catch(() => null)
    const own = pending && items.find((item) => item.id === pending.id)
    if (!own) return { last_seq: 0, epoch: 0, messages: [], problem: 'not_in_room' }
    await shelf.write(
      new Map([
        [roomName(roomId), written({ state: pending.state, seq: own.seq - 1, last_id: null, halted: false })],
      ]),
    )
    return take({ ...asked, items: items.filter((item) => item.seq >= own.seq) })
  }

  /** Goes back to the last place this device shares with the server. What it has from there on stays readable here. */
  async function retrace({ room_id: roomId, items, is_start: isStart }: Asked<'retrace'>): Promise<{ found: boolean }> {
    const room = await load(roomId)
    if (!room) return { found: true }
    const shared = await past.lastShared(roomId, items)
    if (!shared && !isStart) return { found: false }
    const changes = new Map<string, Uint8Array | null>()
    const seq = shared?.seq ?? 0
    const { messages, lostKeys } = await past.setAside(changes, roomId, seq, new Date())
    changes.set(roomName(roomId), written({ ...room, seq, last_id: shared?.id ?? null, halted: room.halted || lostKeys }))
    await shelf.write(changes)
    await file(messages)
    caughtUp.delete(roomId)
    return { found: true }
  }

  const file = (messages: readonly KeptMessage[]) =>
    index.add(messages.filter((one) => one.refused === null && one.text).map((one) => ({ place: `${one.room_id}:${one.seq}`, text: one.text })))

  return {
    take,
    retrace,

    start: async () => {
      const groupId = crypto.getRandomValues(new Uint8Array(32))
      const { state, groupInfo } = await groups.start(groupId, book.head())
      const name = toHex(groupId)
      await shelf.write(new Map([[`started:${name}`, written({ state, seq: 0, last_id: null, halted: false })]]))
      return { group_id: toBase64(groupId), group_info: toBase64(groupInfo) }
    },

    name: async (groupId: string, roomId: string) => {
      const started = `started:${toHex(fromBase64(groupId))}`
      const stored = await shelf.read(started)
      if (!stored) throw new ChatProblem('not_found', 'This device did not start that conversation.')
      const changes = new Map<string, Uint8Array | null>([
        [roomName(roomId), stored],
        [groupName(roomId), fromBase64(groupId)],
        [started, null],
      ])
      past.putMembers(changes, roomId, [{ user_id: own.userId, device_id: own.deviceId }])
      await shelf.write(changes)
      caughtUp.add(roomId)
    },

    joined: async (roomId: string, groupId: Bytes, state: ClientState) => {
      // The server cannot read an invitation, so whoever wrote it may have put anything in
      if (!sameBytes(groupId, state.groupContext.groupId)) throw new ChatProblem('not_found', 'This invitation is to another conversation.')
      const known = await load(roomId).catch(() => null)
      // A welcome for an earlier time must not take the place of what this device has now
      if (known && !known.halted && epochOf(known.state) >= epochOf(state)) return epochOf(known.state)
      if (compareKnown(state) === 'other') throw new ChatProblem('not_found', 'This invitation goes with another key log.')
      await shelf.write(new Map([await sameGroup(roomId, state), [roomName(roomId), written({ state, seq: 0, last_id: null, halted: false })]]))
      caughtUp.delete(roomId)
      return epochOf(state)
    },

    change: async (roomId: string, add: readonly NewMember[], remove: number[]): Promise<Change> => {
      const room = await usable(roomId)
      const packages = add.map((one) => {
        const keyPackage = readKeyPackage(fromBase64(one.package))
        const device = deviceOfPackage(keyPackage)
        if (device?.device_id !== one.device_id || device.user_id !== one.user_id) throw new ChatProblem('stranger', 'The server offered a key of somebody else.')
        if (book.device(one.device_id)?.revoked) throw new ChatProblem('stale', 'That device was removed.')
        return keyPackage
      })
      const prepared = await groups.change(room.state, packages, remove, book.head()).catch((error: unknown) => {
        if (groups.missedDevice()) throw new ChatProblem('needs_log', 'The key log does not name one of the devices yet.')
        throw error
      })
      return answer(roomId, prepared)
    },

    rejoin: async (roomId: string, groupInfo: string): Promise<Change> => {
      if (book.isForked()) throw new ChatProblem('forked_log', FORKED)
      const prepared = await groups.rejoin(fromBase64(groupInfo), book.head()).catch((error: unknown) => {
        if (groups.missedDevice()) throw new ChatProblem('needs_log', 'The key log does not name one of the devices yet.')
        throw error
      })
      const group = await sameGroup(roomId, prepared.state)
      // The server holds a description against the change it came with
      if (compareKnown(prepared.state) === 'other') return book.distrust()
      // What came before stays readable on this device, but its keys for the room are of no more use
      await shelf.write(new Map<string, Uint8Array | null>([group, [roomName(roomId), null]]))
      caughtUp.delete(roomId)
      return answer(roomId, prepared)
    },

    dropChange: (roomId: string) => shelf.write(new Map([[pendingName(roomId), null]])),

    standing: async (roomId: string): Promise<RoomStanding | null> => {
      try {
        const room = await load(roomId)
        return room && { epoch: epochOf(room.state), last_seq: room.seq, halted: room.halted }
      } catch (error) {
        if (error instanceof BrokenSeal) return { epoch: 0, last_seq: 0, halted: true }
        throw error
      }
    },

    write: async ({ text, ...audience }: Omit<Asked<'write'>, 'files'>, attachments: SentFile[]): Promise<OutgoingMessage> => {
      const room = await readyFor(audience)
      const { room_id: roomId, server_epoch: serverEpoch } = audience
      const id = crypto.randomUUID()
      const payload: MessagePayload = {
        room_id: roomId,
        epoch: serverEpoch,
        sender_user_id: own.userId,
        sender_device_id: own.deviceId,
        text,
        attachments,
      }
      const frankingKey = crypto.getRandomValues(new Uint8Array(32))
      const exact = canonicalPayload(payload)
      const bound = await commitment(frankingKey, exact)
      const { state, wire } = await groups.seal(room.state, packMessage(frankingKey, exact), join(uuidBytes(id), bound))
      const message: KeptMessage = { ...payload, id, seq: 0, sent_at: '', franking_key: toBase64(frankingKey), refused: null }
      // Kept before anything leaves: the same keys must never encrypt a second message
      await shelf.write(
        new Map([
          [roomName(roomId), written({ ...room, state })],
          [unsentName(roomId, id), keep(message)],
        ]),
      )
      return { id, wire: toBase64(wire), commitment: toBase64(bound), attachment_ids: attachments.map((file) => file.attachment_id) }
    },

    dropMessage: (roomId: string, id: string) => shelf.write(new Map([[unsentName(roomId, id), null]])),

    kept: async (roomId: string, seq: number): Promise<KeptMessage> => {
      await pace()
      const stored = await shelf.read(messageName(roomId, seq)).catch(() => null)
      const message = stored && readKept(stored)
      if (!message || message.refused !== null) throw new ChatProblem('not_found', 'This device does not have that message.')
      return message
    },

    readMessages: async (roomId: string, beforeSeq: number | null, limit: number): Promise<MessagePage> => {
      const before = beforeSeq === null ? undefined : messageName(roomId, beforeSeq)
      const names = await shelf.names(`message:${roomId}:`, { before, limit })
      const found: ShownMessage[] = []
      for (const name of names) {
        await pace()
        const stored = await shelf.read(name).catch(() => null)
        if (stored) found.push(shown(readKept(stored)))
      }
      const last = await load(roomId).catch(() => null)
      const oldest = names.at(-1)
      const earliest = oldest !== undefined && names.length === limit ? seqIn(oldest) : null
      return {
        messages: found.reverse(),
        notes: await past.notes(roomId, earliest ?? 0, beforeSeq),
        before_seq: earliest,
        last_seq: last?.seq ?? 0,
      }
    },

    exportFor: async (audience: Audience, label: string, make: (epoch: number) => Bytes, length: number) => {
      const room = await readyFor(audience)
      return groups.export(room.state, label, make(epochOf(room.state)), length)
    },

    /** Whose device holds which place, and under which epoch. */
    places: async (roomId: string) => {
      const { state } = await usable(roomId)
      return { epoch: epochOf(state), places: placesOf(state) }
    },
  }
}

const outside = (envelope: Envelope): KeptMessage => ({
  id: envelope.id,
  seq: envelope.seq,
  room_id: envelope.room_id,
  epoch: envelope.epoch,
  sender_user_id: envelope.sender_user_id,
  sender_device_id: envelope.sender_device_id,
  sent_at: envelope.created_at,
  text: '',
  attachments: [],
  franking_key: '',
  refused: null,
})

export const proofOf = (message: KeptMessage): MessageProof => ({
  envelope_id: message.id,
  franking_key: message.franking_key,
  message: {
    room_id: message.room_id,
    epoch: message.epoch,
    sender_user_id: message.sender_user_id,
    sender_device_id: message.sender_device_id,
    text: message.text,
    attachments: message.attachments,
  },
})

import { OutdatedRecordError, StepUpRequiredError, UserFacingError } from '@/lib/errors'
import { ConflictError, NotFoundError } from '@/lib/storeTypes'
import type { Bytes } from '../model/bytes'
import type { ChatBridge } from '../workerBridge'
import type { ChatApi } from './chatApi'
import type { NewMember } from '../model/workerProtocol'
import type { Envelope, NewRoom, Room } from './types'

const TRIES = 3
// A change that lets everyone in at once could be larger than the server takes
const LET_IN_AT_ONCE = 50
/** How far back one look goes when the server lost something. */
const LOOK_BACK = 200
const MORE_KEYS_LATER = 'rate_limited'
const SHOWN_LESS =
  'The server does not show this browser every device key that others in this conversation saw. Nothing is sent from here. Try again later. If this stays, tell KenyaHELP in person or by phone.'

export const codeOf = (error: unknown): string | null => (error instanceof UserFacingError ? error.code : null)

const SERVER_BROKE = 'server_error'

/** A refusal is what the server says in its own words. After anything else it may have taken the change in all the same. */
function isRefusal(error: unknown): boolean {
  if (error instanceof ConflictError || error instanceof NotFoundError || error instanceof OutdatedRecordError || error instanceof StepUpRequiredError) return true
  return error instanceof UserFacingError && !error.retryable && error.code !== null && error.code !== SERVER_BROKE
}

/** Whatever was sent has to be kept until it is known whether it arrived. */
const isUnsure = (error: unknown) => !isRefusal(error)

/** Another device was first. What was sent no longer fits, and has to be made again. */
const isOvertaken = (error: unknown) => error instanceof ConflictError || (error instanceof OutdatedRecordError && codeOf(error) !== 'room_frozen')

/** The worker holds these against the room's own state before anything leaves this device. */
const audienceOf = (room: Room) => ({ room_id: room.id, server_epoch: room.current_epoch, people: room.people.map((person) => person.user_id), is_direct: room.kind === 'direct' })

/** Somebody may have come or gone between two questions, so one look is no proof of a stranger. */
const isWorthAnotherLook = (error: unknown) => ['stale', 'stranger'].includes(codeOf(error) ?? '')

export interface OutgoingFile {
  handle: string
  attachment_id: string
}

export interface KeeperTools {
  api: ChatApi
  ask: ChatBridge['ask']
  deviceId: string
  userId: string
  followLog: () => Promise<void>
  onForked: () => void
  letInAtOnce?: number
}

export type RoomKeeper = ReturnType<typeof roomKeeper>

/** Keeps this device's keys for each room in step with the server, and sends under them. */
export function roomKeeper({ api, ask, deviceId, userId, followLog, onForked, letInAtOnce = LET_IN_AT_ONCE }: KeeperTools) {
  const queues = new Map<string, Promise<unknown>>()

  /** Two pieces of work on one room at once would each change its keys from the same start. */
  function inTurn<T>(roomId: string, work: () => Promise<T>): Promise<T> {
    const result = (queues.get(roomId) ?? Promise.resolve()).then(work)
    const settled = result.catch(() => undefined)
    queues.set(roomId, settled)
    void settled.then(() => {
      if (queues.get(roomId) === settled) queues.delete(roomId)
    })
    return result
  }

  const askWatching: ChatBridge['ask'] = (name, input) =>
    ask(name, input).catch((error: unknown) => {
      if (codeOf(error) === 'forked_log') onForked()
      throw error
    })

  /** Asks the worker, and shows it the rest of the key log when it says it is missing some. */
  const askKnowing: ChatBridge['ask'] = async (name, input) => {
    try {
      return await askWatching(name, input)
    } catch (error) {
      if (codeOf(error) !== 'needs_log') throw error
      await followLog()
      return askWatching(name, input).catch((again: unknown) => {
        throw codeOf(again) === 'needs_log' ? new UserFacingError(SHOWN_LESS, { code: 'needs_log' }) : again
      })
    }
  }

  /**
   * Null when the invitation opens nothing here, or still names what the key log does not have once that is read to its
   * end. Any other failure may pass, and joining anew would lose what the invitation still opens.
   */
  async function joinWith(roomId: string, welcome: string) {
    const { group_id } = await api.getRoom(roomId)
    return askKnowing('join', { room_id: roomId, group_id, welcome }).catch((error: unknown) => {
      if (['not_found', 'needs_log'].includes(codeOf(error) ?? '')) return null
      throw error
    })
  }

  /** Sends the same thing again while nobody knows whether it arrived. The server answers a repeated id like the first. */
  async function deliver(send: () => Promise<Envelope>): Promise<Envelope> {
    for (let attempt = 1; ; attempt += 1) {
      try {
        return await send()
      } catch (error) {
        if (!isUnsure(error) || attempt === TRIES) throw error
        await new Promise((resolve) => setTimeout(resolve, 500 * attempt))
      }
    }
  }

  async function rejoin(roomId: string): Promise<void> {
    for (let attempt = 1; ; attempt += 1) {
      await followLog()
      const { group_info } = await api.getGroupInfo(roomId)
      const change = await askKnowing('rejoin', { room_id: roomId, group_info })
      try {
        const envelope = await deliver(() => api.sendCommit(roomId, deviceId, change))
        await ask('take', { room_id: roomId, asked_after: null, items: [envelope], is_all: false })
        return
      } catch (error) {
        if (isUnsure(error)) throw error
        await ask('dropChange', { room_id: roomId })
        if (codeOf(error) === 'member_removal_commit_required') {
          throw new UserFacingError('Someone who is already in this conversation has to open it before this device can join.', { code: codeOf(error) })
        }
        if (!isOvertaken(error) || attempt === TRIES) throw error
      }
    }
  }

  /** Joins with an invitation that is still waiting. It stays on the server until `joinWelcomed` has dealt with all it asks for. */
  async function joinInvited(roomId: string): Promise<boolean> {
    const waiting = (await api.listWelcomes(deviceId)).filter((welcome) => welcome.room_id === roomId).sort((a, b) => b.epoch - a.epoch)
    if (waiting.length > 0) await followLog()
    for (const { welcome } of waiting) {
      if (await joinWith(roomId, welcome)) return true
    }
    return false
  }

  /** The server was put back to an earlier copy. Looks further and further back for something this device has as well. */
  async function retrace(roomId: string, from: number): Promise<void> {
    for (let before = from; ; ) {
      const after = Math.max(before - LOOK_BACK, 0)
      const items: Envelope[] = []
      for (let at = after, more = true; more && at < before; ) {
        const page = await api.listEnvelopes(roomId, at)
        items.push(...page.items)
        at = page.items.at(-1)?.seq ?? before
        more = page.has_more
      }
      if ((await ask('retrace', { room_id: roomId, items, is_start: after === 0 })).found) return
      before = after
    }
  }

  /** Reads the room to its end. The last place read is the answer. */
  async function read(roomId: string): Promise<number> {
    let mishaps = 0
    let isInvitationTried = false
    const mend = async (repair: () => Promise<void>, failure = new UserFacingError('This device cannot follow the conversation. Reload the page and try again.')) => {
      mishaps += 1
      if (mishaps > TRIES) throw failure
      await repair()
    }
    for (;;) {
      const standing = await ask('standing', { room_id: roomId })
      if (!standing || standing.halted) {
        if (!isInvitationTried) {
          isInvitationTried = true
          // Joining anew would leave everything written since the invitation unreadable
          if (await joinInvited(roomId)) continue
        }
        await mend(() => rejoin(roomId))
        continue
      }
      // From the last one it has, which shows whether the server still has the same
      const after = Math.max(standing.last_seq - 1, 0)
      const { items, has_more } = await api.listEnvelopes(roomId, after)
      if (items.length === 0 && standing.last_seq > 0 && (await api.getRoom(roomId)).last_seq < standing.last_seq) {
        await mend(() => retrace(roomId, standing.last_seq))
        continue
      }
      const { problem, last_seq } = await askWatching('take', { room_id: roomId, asked_after: after, items, is_all: !has_more })
      if (problem === 'needs_log') await mend(followLog, new UserFacingError(SHOWN_LESS, { code: problem }))
      else if (problem === 'restored') await mend(() => retrace(roomId, standing.last_seq))
      else if (problem !== null) await mend(() => rejoin(roomId))
      else if (!has_more) return last_seq
    }
  }

  function leavesToRemove(room: Room): number[] {
    const owners = new Map(room.devices.map((device) => [device.id, device.user_id]))
    const mustGo = (id: string) => room.removals.some((removal) => (removal.device_id === null ? removal.user_id === owners.get(id) : removal.device_id === id))
    return room.leaves.filter((leaf) => leaf.device_id !== deviceId && mustGo(leaf.device_id)).map((leaf) => leaf.leaf_index)
  }

  interface Wanted {
    /** People whose devices should be let in. */
    people?: readonly string[]
    /** Changes the keys even when nobody comes or goes. */
    isRefresh?: boolean
  }

  /** Brings the encryption in line with who is in the room. */
  async function adjust(roomId: string, { people = [], isRefresh = false }: Wanted = {}): Promise<void> {
    const claimed = new Map<string, NewMember>()
    const asked = new Set<string>()
    for (let attempt = 1; ; attempt += 1) {
      await read(roomId)
      const room = await api.getRoom(roomId)
      const inside = new Set(room.leaves.map((leaf) => leaf.device_id))
      const outside = new Set(room.devices.filter((device) => !device.is_revoked && !inside.has(device.id)).map((device) => device.user_id))
      for (const person of people.filter((id) => outside.has(id) && !asked.has(id))) {
        asked.add(person)
        // A device left out here joins by itself the next time its owner opens the conversation
        const keys = await api.claimKeys(roomId, person).catch((error: unknown) => {
          if (codeOf(error) === MORE_KEYS_LATER) return []
          throw error
        })
        for (const key of keys) claimed.set(key.device_id, { package: key.package, device_id: key.device_id, user_id: person })
      }
      const waiting = [...claimed.values()].filter((key) => !inside.has(key.device_id))
      const add = waiting.slice(0, letInAtOnce)
      const remove = leavesToRemove(room)
      if (add.length === 0 && remove.length === 0 && !isRefresh) return
      await followLog()
      const change = await askKnowing('change', { room_id: roomId, add, remove })
      try {
        await deliver(() => api.sendCommit(roomId, deviceId, change))
        await read(roomId)
        if (waiting.length === add.length) return
        attempt = 0
      } catch (error) {
        if (!isUnsure(error)) await ask('dropChange', { room_id: roomId })
        if (!isOvertaken(error) || attempt === TRIES) throw error
      }
    }
  }

  async function send(roomId: string, text: string, files: OutgoingFile[]): Promise<void> {
    for (let attempt = 1; ; attempt += 1) {
      await read(roomId)
      const room = await api.getRoom(roomId)
      if (room.needs_removal && attempt < TRIES) {
        await adjust(roomId)
        continue
      }
      const message = await ask('write', { ...audienceOf(room), text, files }).catch((error: unknown) => {
        if (isWorthAnotherLook(error) && attempt < TRIES) return null
        throw error
      })
      if (!message) continue
      try {
        await deliver(() => api.sendMessage(roomId, deviceId, message))
      } catch (error) {
        if (isUnsure(error)) {
          throw new UserFacingError('It is not certain that your message arrived. Check the conversation before you send it again.', { code: 'unsure' })
        }
        await ask('dropMessage', { room_id: roomId, id: message.id })
        if (!isOvertaken(error) || attempt === TRIES) throw error
        continue
      }
      await read(roomId)
      return
    }
  }

  async function shareCallKeys(roomId: string, callId: string, missing: (epoch: number) => readonly number[]): Promise<number> {
    for (let attempt = 1; ; attempt += 1) {
      const room = await api.getRoom(roomId)
      const audience = audienceOf(room)
      const wanted = missing(audience.server_epoch)
      if (wanted.length > 0 && room.needs_removal) {
        if (attempt === TRIES) throw new UserFacingError('Someone is still being taken out of this conversation. Try again in a moment.', { code: 'stale', retryable: true })
        await adjust(roomId).catch((error: unknown) => {
          if (!isOvertaken(error)) throw error
        })
        await read(roomId)
        continue
      }
      try {
        for (const rejoin_seq of wanted) await askWatching('shareCallKey', { ...audience, call_session_id: callId, rejoin_seq })
        return audience.server_epoch
      } catch (error) {
        if (!isWorthAnotherLook(error) || attempt === TRIES) throw error
        await read(roomId)
      }
    }
  }

  async function joinWelcomed(): Promise<void> {
    for (const { id, room_id, welcome } of await api.listWelcomes(deviceId)) {
      // One invitation that fails must not keep the others waiting. It stays, and is tried again.
      await inTurn(room_id, async () => {
        await followLog()
        try {
          // Reading the room joins it anew when the invitation no longer opens
          const joined = await joinWith(room_id, welcome)
          await read(room_id)
          if (joined?.refresh_soon) await adjust(room_id, { isRefresh: true })
        } catch (error) {
          // Whoever lost their place in the room meanwhile has no use for the invitation
          if (!(error instanceof NotFoundError)) throw error
        }
        await api.deleteWelcome(deviceId, id)
      }).catch(() => undefined)
    }
  }

  return {
    joinWelcomed,
    read: (roomId: string) => inTurn(roomId, () => read(roomId)),

    /** Takes in what came over the live connection, and asks for the rest when something is missing in between. */
    receive: (roomId: string, items: Envelope[]) =>
      inTurn(roomId, async () => {
        const newest = Math.max(...items.map((item) => item.seq))
        const taken = await askWatching('take', { room_id: roomId, asked_after: null, items, is_all: false })
        // Anything older than what is here is a repetition, or comes from a server that was put back
        return taken.problem === null && taken.last_seq === newest ? newest : read(roomId)
      }),

    /** Takes out devices that lost their place. Until someone does, nobody can write in the room. */
    clearOut: (roomId: string) => inTurn(roomId, () => adjust(roomId)),
    /** Changes the room's keys, so that whoever was taken out before cannot follow. */
    refresh: (roomId: string) => inTurn(roomId, () => adjust(roomId, { isRefresh: true })),
    /**
     * Lets devices of these people in. When it fails they are in the room all the same, and each of their devices joins
     * by itself once its owner opens the conversation.
     */
    letIn: (roomId: string, people: readonly string[]) => inTurn(roomId, () => adjust(roomId, { people })),
    send: (roomId: string, text: string, files: OutgoingFile[]) => inTurn(roomId, () => send(roomId, text, files)),
    /**
     * Has the worker of a call given the keys of these connections, under the same conditions as a message. `missing`
     * names the connections that have none under an epoch. That epoch is the answer.
     */
    shareCallKeys: (roomId: string, callId: string, missing: (epoch: number) => readonly number[]) => inTurn(roomId, () => shareCallKeys(roomId, callId, missing)),

    open: async (input: Omit<NewRoom, 'group_id' | 'group_info' | 'device_id'>): Promise<string> => {
      await followLog()
      const started = await ask('startRoom', null)
      const request = { ...input, ...started, device_id: deviceId }
      const room = await api.createRoom(request).catch((error: unknown) => {
        if (!isUnsure(error)) throw error
        // The same group gives the same room, so asking again starts no second one
        return api.createRoom(request)
      })
      await ask('nameRoom', { group_id: started.group_id, room_id: room.id })
      await inTurn(room.id, () => adjust(room.id, { people: [userId, ...input.people.map((person) => person.user_id)] })).catch(() => undefined)
      return room.id
    },

    addFile: async (roomId: string, bytes: Bytes): Promise<OutgoingFile> => {
      const { handle, ciphertext, sha256 } = await ask('sealFile', { bytes }, [bytes.buffer])
      return { handle, attachment_id: await api.addFile(roomId, ciphertext, sha256) }
    },
  }
}

import { OutdatedRecordError, UserFacingError } from '@/lib/errors'
import { NotFoundError } from '@/lib/storeTypes'
import { ChatProblem } from '../workers/core/problem'
import type { TestDevice, TestServer } from '../workers/testing'
import type { ChatBridge } from '../workerBridge'
import type { ChatApi } from './chatApi'
import type { ClaimedKey, Room, Welcome } from './types'

const AT = '2026-12-26T09:00:00Z'

/** Asks a worker that runs in the test, and fails as the page's bridge would. */
export const askOf =
  (device: TestDevice): ChatBridge['ask'] =>
  (name, input) =>
    device.worker.answer(name, input).catch((error: unknown) => {
      throw error instanceof ChatProblem ? new UserFacingError(error.message, { code: error.code }) : error
    })

/** A few rooms as the server keeps them: who is in each, and which devices hold a place in its encryption. */
export class TestOffice {
  readonly server: TestServer
  readonly devices: TestDevice[]
  readonly people = new Map<string, string[]>()
  readonly leaves = new Map<string, string[]>()
  readonly removals = new Map<string, string[]>()
  readonly welcomes: (Welcome & { deviceId: string })[] = []
  readonly calls: string[] = []
  /** Runs before a request of this name is answered. What it throws is the answer. */
  readonly before = new Map<string, () => void | Promise<void>>()
  /** Runs once the server has done what was asked, as when the answer is lost on the way back. */
  readonly after = new Map<string, () => void>()
  /** The devices each change lets in, which the change itself says only in its own encoding. */
  readonly #letIn = new Map<string, readonly string[]>()

  constructor(server: TestServer, devices: TestDevice[]) {
    this.server = server
    this.devices = devices
  }

  askFor(device: TestDevice): ChatBridge['ask'] {
    const ask = askOf(device)
    return async (name, input) => {
      const output = await ask(name, input)
      if (name === 'change') {
        const { add } = input as { add: { device_id: string }[] }
        this.#letIn.set((output as { id: string }).id, add.map((one) => one.device_id))
      }
      return output
    }
  }

  #room(id: string): Room {
    const room = this.server.room(id)
    const people = this.people.get(id) ?? []
    const removals = this.removals.get(id) ?? []
    return {
      id,
      kind: 'direct',
      title: '',
      beneficiary_id: null,
      is_safeguarding: false,
      is_open_to_donors: false,
      current_epoch: room.epoch,
      last_seq: room.envelopes.length,
      last_read_seq: 0,
      is_manager: true,
      needs_removal: removals.length > 0,
      is_paused: false,
      last_activity_at: AT,
      people: people.map((user_id) => ({ user_id, name: 'Asha Test', capacity: 'member', is_manager: false, joined_at: AT })),
      group_id: room.groupId,
      devices: this.devices.map((device) => ({
        id: device.deviceId,
        user_id: device.userId,
        public_key: '',
        approved_by_passkey: false,
        confirmed_by_device_id: null,
        is_revoked: !people.includes(device.userId),
      })),
      leaves: (this.leaves.get(id) ?? []).flatMap((device_id, leaf_index) => (device_id ? [{ leaf_index, device_id }] : [])),
      removals: removals.map((user_id) => ({ user_id, device_id: null })),
    }
  }

  apiFor(caller: TestDevice): ChatApi {
    const known: Partial<ChatApi> = {
      getKeyLog: async (after) => this.server.part(after),
      getRoom: async (id) => this.#room(id),
      listRooms: async () => [...this.server.rooms.keys()].map((id) => this.#room(id)),
      createRoom: async (input) => {
        const id = this.server.open(input)
        this.people.set(id, [caller.userId, ...input.people.map((person) => person.user_id)])
        this.leaves.set(id, [caller.deviceId])
        return this.#room(id)
      },
      claimKeys: async (_id, userId) =>
        Promise.all(
          this.devices.filter((device) => device.userId === userId).map(async (device): Promise<ClaimedKey> => ({ ...(await device.onePackage()), public_key: '', is_last_resort: false })),
        ),
      getGroupInfo: async (id) => ({ epoch: this.server.room(id).epoch, group_info: this.server.room(id).groupInfo }),
      listEnvelopes: async (id, after) => ({ items: this.server.room(id).envelopes.slice(after), has_more: false }),
      listWelcomes: async (deviceId) => this.welcomes.filter((welcome) => welcome.deviceId === deviceId),
      deleteWelcome: async (_deviceId, id) => {
        this.welcomes.splice(this.welcomes.findIndex((welcome) => welcome.id === id), 1)
      },
      sendMessage: async (id, _deviceId, message) => {
        if ((this.removals.get(id) ?? []).length > 0) throw new OutdatedRecordError('Someone must be taken out first.', { code: 'member_removal_commit_required' })
        const sent = this.server.room(id).envelopes.find((envelope) => envelope.id === message.id)
        return sent ?? this.server.message(id, caller, message)
      },
      sendCommit: async (id, _deviceId, change) => {
        const sent = this.server.room(id).envelopes.find((envelope) => envelope.id === change.id)
        if (sent) return sent
        const envelope = this.server.commit(id, caller, change)
        this.#follow(id, caller, change)
        return envelope
      },
    }
    return new Proxy(known as ChatApi, {
      get: (target, name: keyof ChatApi) => {
        const answer = target[name] as ((...input: unknown[]) => Promise<unknown>) | undefined
        return async (...input: unknown[]) => {
          this.calls.push(name)
          await this.before.get(name)?.()
          if (!answer) throw new NotFoundError()
          const result = await answer(...input)
          this.after.get(name)?.()
          return result
        }
      },
    })
  }

  #follow(id: string, caller: TestDevice, change: Parameters<ChatApi['sendCommit']>[2]) {
    const leaves = this.leaves.get(id) ?? []
    for (const [at, device] of leaves.entries()) {
      const owner = this.devices.find((one) => one.deviceId === device)?.userId ?? ''
      if ((this.removals.get(id) ?? []).includes(owner)) leaves[at] = ''
    }
    this.removals.delete(id)
    const place = (deviceId: string) => {
      if (leaves.includes(deviceId)) return
      const free = leaves.indexOf('')
      leaves[free === -1 ? leaves.length : free] = deviceId
    }
    if (!change.welcome) {
      place(caller.deviceId)
      return
    }
    const invited = this.#letIn.get(change.id) ?? []
    for (const device of this.devices.filter((one) => invited.includes(one.deviceId))) {
      place(device.deviceId)
      this.welcomes.push({ id: crypto.randomUUID(), deviceId: device.deviceId, room_id: id, epoch: this.server.room(id).epoch, welcome: change.welcome, created_at: AT })
    }
  }
}

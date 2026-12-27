import { fromBase64, join, toBase64, toHex, type Bytes } from '../model/bytes'
import { entryHash, FIRST_HEAD, type KeyEvent, type KeyLogEntry } from '../model/keyLog'
import type { Change, Envelope, KeyLogPart, NewMember, OutgoingMessage } from '../model/workerProtocol'
import { chatWorker, type ChatWorker } from './core/chatWorker'
import type { Shelf } from './core/shelf'

/** A store in memory that can be put back to an earlier moment, as a restored disk image would do. */
export function memoryShelf(items = new Map<string, unknown>()): Shelf & { items: Map<string, unknown> } {
  return {
    items,
    read: (name) => Promise.resolve(items.get(name) ?? null),
    write: (changes) => {
      for (const [name, value] of changes) {
        if (value === null) items.delete(name)
        else items.set(name, value)
      }
      return Promise.resolve()
    },
    names: (prefix, page) => {
      const found = [...items.keys()].filter((name) => name.startsWith(prefix) && (!page?.before || name < page.before)).sort()
      return Promise.resolve(page ? found.reverse().slice(0, page.limit) : found)
    },
  }
}

export class TestServer {
  readonly log: KeyLogPart['items'] = []
  readonly rooms = new Map<string, { groupId: string; groupInfo: string; epoch: number; envelopes: Envelope[]; welcomes: string[] }>()

  async addEntry(event: KeyEvent, userId: string, deviceId: string, publicKey: Uint8Array): Promise<void> {
    const last = this.log.at(-1)
    const entry: KeyLogEntry = {
      sequence: this.log.length + 1,
      event,
      user_id: userId,
      device_id: deviceId,
      public_key_hex: toHex(publicKey),
      created_at: '2026-12-26T08:00:00.123456Z',
    }
    const hash = await entryHash(last ? fromBase64(last.entry_hash) : FIRST_HEAD.hash, entry)
    this.log.push({ ...entry, entry_hash: toBase64(hash) })
  }

  part(after = 0): KeyLogPart & { asked_after: number } {
    return { asked_after: after, head_sequence: this.log.length, head_hash: this.log.at(-1)?.entry_hash ?? toBase64(FIRST_HEAD.hash), items: this.log.slice(after) }
  }

  /** A server whose log has another entry than this one after the first few. */
  async splitAfter(entries: number): Promise<TestServer> {
    const other = new TestServer()
    other.log.push(...this.log.slice(0, entries))
    await other.addEntry('device_enrolled', crypto.randomUUID(), crypto.randomUUID(), new Uint8Array(65).fill(5))
    return other
  }

  /** What a server would show that hides one entry behind another. */
  async anotherPart(after: number): Promise<KeyLogPart & { asked_after: number }> {
    return (await this.splitAfter(after)).part(after)
  }

  open({ group_id: groupId, group_info: groupInfo }: { group_id: string; group_info: string }): string {
    const id = crypto.randomUUID()
    this.rooms.set(id, { groupId, groupInfo, epoch: 0, envelopes: [], welcomes: [] })
    return id
  }

  /** Remembers a room as it is now. Calling the answer puts the server back to it, as a restored copy would. */
  keep(id: string): () => void {
    const { envelopes, ...kept } = this.room(id)
    const then = [...envelopes]
    return () => void Object.assign(this.room(id), kept, { envelopes: [...then] })
  }

  room(id: string) {
    const room = this.rooms.get(id)
    if (!room) throw new Error('No such room.')
    return room
  }

  #file(roomId: string, sender: TestDevice, one: Pick<Envelope, 'id' | 'kind' | 'wire' | 'attachment_ids' | 'commitment'>): Envelope {
    const room = this.room(roomId)
    const envelope: Envelope = {
      ...one,
      room_id: roomId,
      seq: room.envelopes.length + 1,
      epoch: room.epoch,
      sender_user_id: sender.userId,
      sender_device_id: sender.deviceId,
      created_at: '2026-12-26T09:00:00Z',
    }
    room.envelopes.push(envelope)
    return envelope
  }

  commit(roomId: string, sender: TestDevice, change: Change): Envelope {
    const envelope = this.#file(roomId, sender, { id: change.id, kind: 'commit', wire: change.wire, attachment_ids: [], commitment: null })
    const room = this.room(roomId)
    room.epoch += 1
    room.groupInfo = change.group_info
    if (change.welcome) room.welcomes.push(change.welcome)
    return envelope
  }

  message(roomId: string, sender: TestDevice, message: OutgoingMessage): Envelope {
    return this.#file(roomId, sender, { ...message, kind: 'application' })
  }
}

/** One person's browser, with the calls the page would make. */
export class TestDevice {
  readonly userId: string
  deviceId = ''
  main = memoryShelf()
  words = memoryShelf()
  readonly server: TestServer
  worker: ChatWorker

  constructor(server: TestServer, userId: string = crypto.randomUUID()) {
    this.userId = userId
    this.server = server
    this.worker = this.#start()
  }

  #start(): ChatWorker {
    const main = this.main
    const words = this.words
    return chatWorker({ hold: () => Promise.resolve(true), open: () => Promise.resolve({ main, words }) })
  }

  static async added(server: TestServer, userId?: string): Promise<TestDevice> {
    const device = new TestDevice(server, userId)
    await device.worker.answer('open', { user_id: device.userId, take_over: false })
    const draft = await device.worker.answer('draftDevice', { user_id: device.userId })
    device.deviceId = draft.device_id
    await device.worker.answer('keepDevice', { passkey: null })
    await server.addEntry('device_enrolled', device.userId, draft.device_id, draft.public_key)
    await device.followLog()
    return device
  }

  /** What is stored now, so that it can be put back later. */
  snapshot = () => new Map(this.main.items)

  async restart(items?: Map<string, unknown>): Promise<void> {
    this.main = memoryShelf(items ?? this.main.items)
    this.worker = this.#start()
    await this.worker.answer('open', { user_id: this.userId, take_over: false })
  }

  /**
   * The invitation to a change of this device, except that it names the key log of another server. A changed browser
   * can send it along with the right change, since no server can read an invitation.
   */
  async spoiledInvitation(log: TestServer, input: { room_id: string; add: NewMember[]; remove: number[] }): Promise<string> {
    const double = new TestDevice(log, this.userId)
    await double.restart(this.snapshot())
    await double.worker.answer('startLogAgain', null)
    await double.worker.answer('followLog', log.part())
    const { welcome } = await double.worker.answer('change', input)
    return welcome ?? ''
  }

  async followLog(): Promise<void> {
    const { sequence } = await this.worker.answer('logPosition', null)
    await this.worker.answer('followLog', this.server.part(sequence))
  }

  async onePackage(): Promise<NewMember> {
    const { packages } = await this.worker.answer('makeKeyPackages', { count: 1, last_resort: false })
    return { package: packages[0], device_id: this.deviceId, user_id: this.userId }
  }

  async startRoom(): Promise<string> {
    const started = await this.worker.answer('startRoom', null)
    const roomId = this.server.open(started)
    await this.worker.answer('nameRoom', { group_id: started.group_id, room_id: roomId })
    return roomId
  }

  async change(roomId: string, add: NewMember[] = [], remove: number[] = []): Promise<void> {
    await this.followLog()
    this.server.commit(roomId, this, await this.worker.answer('change', { room_id: roomId, add, remove }))
    await this.sync(roomId)
  }

  /** Takes an invitation to a room, the newest unless another is given. */
  accept(roomId: string, welcome = this.server.room(roomId).welcomes.at(-1) ?? ''): Promise<{ epoch: number; refresh_soon: boolean }> {
    return this.worker.answer('join', { room_id: roomId, group_id: this.server.room(roomId).groupId, welcome })
  }

  async join(roomId: string): Promise<{ epoch: number; refresh_soon: boolean }> {
    await this.followLog()
    const joined = await this.accept(roomId)
    await this.sync(roomId)
    return joined
  }

  async rejoin(roomId: string): Promise<void> {
    await this.followLog()
    const change = await this.worker.answer('rejoin', { room_id: roomId, group_info: this.server.room(roomId).groupInfo })
    const envelope = this.server.commit(roomId, this, change)
    await this.worker.answer('take', { room_id: roomId, asked_after: null, items: [envelope], is_all: true })
  }

  async sync(roomId: string) {
    const standing = await this.worker.answer('standing', { room_id: roomId })
    const after = standing?.last_seq ?? 0
    const items = this.server.room(roomId).envelopes.slice(after)
    return this.worker.answer('take', { room_id: roomId, asked_after: after, items, is_all: true })
  }

  write(roomId: string, text: string, files: { handle: string; attachment_id: string }[] = []): Promise<OutgoingMessage> {
    const people = this.server.log.map((entry) => entry.user_id)
    return this.worker.answer('write', { room_id: roomId, server_epoch: this.server.room(roomId).epoch, people, is_direct: false, text, files })
  }

  async say(roomId: string, text: string, files: { handle: string; attachment_id: string }[] = []): Promise<Envelope> {
    const envelope = this.server.message(roomId, this, await this.write(roomId, text, files))
    await this.sync(roomId)
    return envelope
  }
}

export async function talking(): Promise<{ server: TestServer; one: TestDevice; two: TestDevice; roomId: string }> {
  const server = new TestServer()
  const one = await TestDevice.added(server)
  const two = await TestDevice.added(server)
  const roomId = await one.startRoom()
  await one.change(roomId, [await two.onePackage()])
  await two.join(roomId)
  return { server, one, two, roomId }
}

const segment = (marker: number, body: Uint8Array): Bytes => join(Uint8Array.of(0xff, marker, (body.length + 2) >> 8, (body.length + 2) & 0xff), body)

/** The outline of a JPEG picture, with whatever a test puts into it. */
export const jpeg = (inside: Uint8Array = new Uint8Array(20), after: Uint8Array = new Uint8Array()): Bytes =>
  join(Uint8Array.of(0xff, 0xd8), segment(0xe0, inside), Uint8Array.of(0xff, 0xd9), after)

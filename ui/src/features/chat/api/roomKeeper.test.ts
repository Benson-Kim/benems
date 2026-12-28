// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { OutdatedRecordError, UserFacingError } from '@/lib/errors'
import { ConflictError } from '@/lib/storeTypes'
import type { Asked, CallKeyMessage } from '../model/workerProtocol'
import { TestDevice, TestServer } from '../workers/testing'
import { codeOf, roomKeeper, type KeeperTools, type RoomKeeper } from './roomKeeper'
import { askOf, TestOffice } from './testing'

const lost = () => new UserFacingError('No connection.', { retryable: true })

describe('keeping a device in step with its rooms', () => {
  let office: TestOffice
  let one: TestDevice
  let two: TestDevice
  let keeperOf: (device: TestDevice, change?: Partial<KeeperTools>) => RoomKeeper
  let mine: RoomKeeper
  let theirs: RoomKeeper
  let roomId: string
  const read = async (device: TestDevice) =>
    (await device.worker.answer('readMessages', { room_id: roomId, before_seq: null, limit: 30 })).messages.map((message) => message.text)

  beforeEach(async () => {
    const server = new TestServer()
    one = await TestDevice.added(server)
    two = await TestDevice.added(server)
    office = new TestOffice(server, [one, two])
    keeperOf = (device, change = {}) =>
      roomKeeper({
        api: office.apiFor(device),
        ask: office.askFor(device),
        letInAtOnce: 2,
        deviceId: device.deviceId,
        userId: device.userId,
        followLog: () => device.followLog(),
        onForked: () => undefined,
        ...change,
      })
    mine = keeperOf(one)
    theirs = keeperOf(two)
    roomId = await mine.open({ kind: 'direct', title: '', people: [{ user_id: two.userId, capacity: 'member' }], own_capacity: 'member', scope_id: null, beneficiary_id: null })
    await theirs.joinWelcomed()
  })

  it('opens a room, lets the other person in, and carries messages both ways', async () => {
    await mine.send(roomId, 'Good morning', [])
    await theirs.read(roomId)
    await theirs.send(roomId, 'Good morning to you', [])
    await mine.read(roomId)
    expect(await read(one)).toEqual(['Good morning', 'Good morning to you'])
    expect(await read(two)).toEqual(['Good morning', 'Good morning to you'])
    expect(office.welcomes).toEqual([])
  })

  describe('giving a call its keys', () => {
    const CALL = crypto.randomUUID()
    let given: CallKeyMessage[]
    let port: MessagePort
    beforeEach(() => {
      const { port1, port2 } = new MessageChannel()
      port = port1
      given = []
      port2.onmessage = ({ data }) => given.push(data)
      one.worker.bindCallMediaPort(port1)
    })
    afterEach(() => port.close())

    it('reads the conversation first when it has moved on', async () => {
      await theirs.refresh(roomId)
      const { epoch } = office.server.room(roomId)
      const asked: number[] = []
      const answer = await mine.shareCallKeys(roomId, CALL, (current) => {
        asked.push(current)
        return [0, 3]
      })
      expect(answer).toBe(epoch)
      expect(new Set(asked)).toEqual(new Set([epoch]))
      await vi.waitFor(() => expect(given.map((key) => [key.epoch, key.rejoin_seq])).toEqual([[epoch, 0], [epoch, 3]]))
    })

    it('takes out first whoever has to go', async () => {
      const before = office.server.room(roomId).epoch
      office.removals.set(roomId, [two.userId])
      const epoch = await mine.shareCallKeys(roomId, CALL, () => [0])
      expect(epoch).toBeGreaterThan(before)
      await vi.waitFor(() => expect(given).toHaveLength(1))
      expect(given[0]).toMatchObject({ epoch, members: [{ user_id: one.userId }] })
    })

    it('gives none while someone who is not listed could use them', async () => {
      office.people.set(roomId, [one.userId])
      await expect(mine.shareCallKeys(roomId, CALL, () => [0])).rejects.toMatchObject({ code: 'stranger' })
      await new Promise((resolve) => setTimeout(resolve, 20))
      expect(given).toEqual([])
    })
  })

  it('sends a message once when the answer was lost', async () => {
    let times = 0
    office.after.set('sendMessage', () => {
      times += 1
      if (times === 1) throw lost()
    })
    await mine.send(roomId, 'Only once', [])
    expect(times).toBe(2)
    await theirs.read(roomId)
    expect(await read(two)).toEqual(['Only once'])
  })

  it('says that nobody knows when no answer comes at all, and shows the message once it does', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, advanceTimeDelta: 200 })
    office.after.set('sendMessage', () => {
      throw lost()
    })
    const error = await mine.send(roomId, 'Did it arrive?', []).catch((reason: unknown) => reason)
    vi.useRealTimers()
    expect(codeOf(error)).toBe('unsure')
    await mine.read(roomId)
    expect(await read(one)).toEqual(['Did it arrive?'])
  })

  it('keeps a message whose answer said only that the server broke', async () => {
    let times = 0
    office.after.set('sendMessage', () => {
      times += 1
      if (times === 1) throw new UserFacingError('Something went wrong on our side.', { code: 'server_error' })
    })
    await mine.send(roomId, 'Kept', [])
    expect(await read(one)).toEqual(['Kept'])
    expect(office.server.room(roomId).envelopes.filter((envelope) => envelope.kind === 'application')).toHaveLength(1)
  })

  it('starts one conversation even when nobody could be let in yet', async () => {
    office.before.set('claimKeys', () => {
      throw lost()
    })
    const id = await mine.open({ kind: 'direct', title: '', people: [{ user_id: two.userId, capacity: 'member' }], own_capacity: 'member', scope_id: null, beneficiary_id: null })
    office.before.delete('claimKeys')
    await theirs.read(id)
    await mine.send(id, 'You came by yourself', [])
    expect(office.server.room(id).envelopes.at(-1)?.kind).toBe('application')
  })

  it('reads what was written before a room was first opened, even when it is opened before its invitation was taken', async () => {
    const id = await mine.open({ kind: 'direct', title: '', people: [{ user_id: two.userId, capacity: 'member' }], own_capacity: 'member', scope_id: null, beneficiary_id: null })
    await mine.send(id, 'Written before you came', [])
    const changes = office.calls.filter((name) => name === 'sendCommit').length
    await theirs.read(id)
    const { messages } = await two.worker.answer('readMessages', { room_id: id, before_seq: null, limit: 30 })
    expect(messages.map((message) => message.text)).toEqual(['Written before you came'])
    expect(office.calls.filter((name) => name === 'sendCommit')).toHaveLength(changes)
    await theirs.joinWelcomed()
    expect(office.welcomes).toEqual([])
  })

  it('keeps an invitation for later when it cannot be used just now', async () => {
    const id = await mine.open({ kind: 'direct', title: '', people: [{ user_id: two.userId, capacity: 'member' }], own_capacity: 'member', scope_id: null, beneficiary_id: null })
    await mine.send(id, 'Written before you came', [])
    const changes = office.calls.filter((name) => name === 'sendCommit').length
    const ask = askOf(two)
    let isOffline = true
    const patchy = roomKeeper({
      api: office.apiFor(two),
      ask: ((name, input) => (name === 'join' && isOffline ? Promise.reject(lost()) : ask(name, input))) as typeof ask,
      deviceId: two.deviceId,
      userId: two.userId,
      followLog: () => two.followLog(),
      onForked: () => undefined,
    })
    await expect(patchy.read(id)).rejects.toMatchObject({ retryable: true })
    await patchy.joinWelcomed()
    expect(office.welcomes.map((welcome) => welcome.room_id)).toEqual([id])
    isOffline = false
    await patchy.read(id)
    const { messages } = await two.worker.answer('readMessages', { room_id: id, before_seq: null, limit: 30 })
    expect(messages.map((message) => message.text)).toEqual(['Written before you came'])
    expect(office.calls.filter((name) => name === 'sendCommit')).toHaveLength(changes)
  })

  it('joins anew when an invitation cannot be opened at all', async () => {
    const id = await mine.open({ kind: 'direct', title: '', people: [{ user_id: two.userId, capacity: 'member' }], own_capacity: 'member', scope_id: null, beneficiary_id: null })
    office.welcomes[0].welcome = office.welcomes[0].welcome.slice(0, 40)
    await theirs.joinWelcomed()
    expect(office.welcomes).toEqual([])
    await mine.send(id, 'Good to see you', [])
    await theirs.read(id)
    const { messages } = await two.worker.answer('readMessages', { room_id: id, before_seq: null, limit: 30 })
    expect(messages.map((message) => message.text)).toEqual(['Good to see you'])
  })

  it.each(['an invitation', 'the description of the room', 'a change', 'a live change'])('warns of the server when %s goes with another key log than it showed here', async (what) => {
    const onForked = vi.fn()
    const isJoining = !what.endsWith('change')
    const other = await office.server.splitAfter(2)
    await office.server.addEntry('device_enrolled', crypto.randomUUID(), crypto.randomUUID(), new Uint8Array(65).fill(4))
    await two.worker.answer('followLog', other.part(2))
    two.followLog = () => Promise.resolve()
    const watching = keeperOf(two, { onForked })
    let id = roomId
    if (isJoining) id = await mine.open({ kind: 'direct', title: '', people: [{ user_id: two.userId, capacity: 'member' }], own_capacity: 'member', scope_id: null, beneficiary_id: null })
    else await one.change(roomId)
    if (what === 'the description of the room') office.welcomes.length = 0
    const reading = what === 'a live change' ? watching.receive(id, office.server.room(id).envelopes.slice(-1)) : watching.read(id)
    await expect(reading).rejects.toMatchObject({ code: 'forked_log' })
    expect(onForked).toHaveBeenCalled()
    await expect(watching.send(roomId, 'Hello', [])).rejects.toMatchObject({ code: 'forked_log' })
  })

  it('tries the other invitations when one fails', async () => {
    const id = await mine.open({ kind: 'direct', title: '', people: [{ user_id: two.userId, capacity: 'member' }], own_capacity: 'member', scope_id: null, beneficiary_id: null })
    const again = await mine.open({ kind: 'direct', title: '', people: [{ user_id: two.userId, capacity: 'member' }], own_capacity: 'member', scope_id: null, beneficiary_id: null })
    office.before.set('listEnvelopes', () => {
      office.before.delete('listEnvelopes')
      throw lost()
    })
    await theirs.joinWelcomed()
    expect(office.welcomes.map((welcome) => welcome.room_id)).toEqual([id])
    expect(await two.worker.answer('standing', { room_id: again })).toMatchObject({ halted: false })
  })

  it('writes the message anew when somebody else changed the keys first', async () => {
    office.before.set('sendMessage', async () => {
      office.before.delete('sendMessage')
      await two.change(roomId)
      throw new ConflictError(null)
    })
    await mine.send(roomId, 'After the change', [])
    await theirs.read(roomId)
    expect(await read(two)).toEqual(['After the change'])
  })

  it('lets many people in a few at a time', async () => {
    const more: TestDevice[] = []
    while (more.length < 3) more.push(await TestDevice.added(office.server))
    office.devices.push(...more)
    office.people.get(roomId)?.push(...more.map((device) => device.userId))
    const before = office.calls.filter((name) => name === 'sendCommit').length
    await mine.letIn(roomId, more.map((device) => device.userId))
    expect(office.calls.filter((name) => name === 'sendCommit')).toHaveLength(before + 2)
    expect(office.leaves.get(roomId)).toHaveLength(5)
  })

  it('takes a removed person out before it sends anything', async () => {
    const three = await TestDevice.added(office.server)
    office.devices.push(three)
    office.people.get(roomId)?.push(three.userId)
    await mine.letIn(roomId, [three.userId])
    await keeperOf(three).joinWelcomed()
    office.people.set(roomId, [one.userId, two.userId])
    office.removals.set(roomId, [three.userId])

    await mine.send(roomId, 'Without them', [])
    expect(office.removals.has(roomId)).toBe(false)
    await theirs.read(roomId)
    expect(await read(two)).toEqual(['Without them'])
    await three.sync(roomId).catch(() => undefined)
    expect(await read(three)).toEqual([])
  })

  it('joins again when its store was put back, and sends nothing before that', async () => {
    const earlier = one.snapshot()
    await mine.send(roomId, 'First', [])
    await mine.send(roomId, 'Second', [])
    await one.restart(earlier)
    const sentBefore = office.server.room(roomId).envelopes.length
    mine = keeperOf(one)
    await mine.send(roomId, 'Third', [])
    const [next] = office.server.room(roomId).envelopes.slice(sentBefore)
    expect(next.kind).toBe('commit')
    await theirs.read(roomId)
    expect(await read(two)).toEqual(['First', 'Second', 'Third'])
  })

  it('goes on after the server was put back to an earlier copy, and keeps what only this device still has', async () => {
    await mine.send(roomId, 'One', [])
    await theirs.read(roomId)
    const putBack = office.server.keep(roomId)
    await mine.send(roomId, 'Lost on the server', [])
    await theirs.read(roomId)
    putBack()
    await theirs.send(roomId, 'Two', [])
    await theirs.send(roomId, 'Three', [])
    await mine.read(roomId)
    for (const device of [one, two]) {
      expect(await read(device)).toEqual(['One', 'Lost on the server', 'Two', 'Three'])
      const { messages, notes } = await device.worker.answer('readMessages', { room_id: roomId, before_seq: null, limit: 30 })
      const [mark] = notes.filter((note) => note.restored)
      expect(mark.seq).toBeGreaterThan(messages[1].seq)
      expect(mark.seq).toBeLessThan(messages[2].seq)
    }
    expect(await one.worker.answer('search', { text: 'lost' })).toHaveLength(1)
  })

  it('takes in a live message whose number it passed before the server was put back', async () => {
    const putBack = office.server.keep(roomId)
    await mine.send(roomId, 'Lost one', [])
    await mine.send(roomId, 'Lost two', [])
    await theirs.read(roomId)
    putBack()
    await mine.send(roomId, 'New', [])
    await theirs.receive(roomId, office.server.room(roomId).envelopes.slice(-1))
    expect(await read(two)).toEqual(['Lost one', 'Lost two', 'New'])
  })

  it('joins anew when the server was put back to before a change of keys', async () => {
    const putBack = office.server.keep(roomId)
    await two.change(roomId)
    await mine.send(roomId, 'Under keys the server lost', [])
    await theirs.read(roomId)
    putBack()
    await mine.send(roomId, 'Under new keys', [])
    await theirs.read(roomId)
    await mine.send(roomId, 'Together again', [])
    await theirs.read(roomId)
    expect(await read(one)).toEqual(['Under keys the server lost', 'Under new keys', 'Together again'])
    expect(await read(two)).toEqual(['Under keys the server lost', 'Together again'])
  })

  it('does not take messages removed for their age for a server that was put back', async () => {
    await mine.send(roomId, 'Old by now', [])
    const api = office.apiFor(one)
    const emptied = new Proxy(api, { get: (target, name: keyof typeof api) => (name === 'listEnvelopes' ? async () => ({ items: [], has_more: false }) : target[name]) })
    const quiet = roomKeeper({ api: emptied, ask: askOf(one), deviceId: one.deviceId, userId: one.userId, followLog: () => one.followLog(), onForked: () => undefined })
    await quiet.read(roomId)
    const { notes } = await one.worker.answer('readMessages', { room_id: roomId, before_seq: null, limit: 30 })
    expect(notes.filter((note) => note.restored)).toEqual([])
  })

  it.each([
    ['another entry of the key log', 3],
    ['an entry the key log does not have', 4],
  ])('comes into a conversation whose invitation names %s', async (_what, shared) => {
    const onForked = vi.fn()
    const { server } = office
    const spoiler = await TestDevice.added(server)
    office.devices.push(spoiler)
    await server.addEntry('device_enrolled', crypto.randomUUID(), crypto.randomUUID(), new Uint8Array(65).fill(4))
    const other = await server.splitAfter(shared)
    const ask = office.askFor(spoiler)
    const spoiling = keeperOf(spoiler, {
      ask: (async (name, input) => {
        if (name !== 'change') return ask(name, input)
        const welcome = await spoiler.spoiledInvitation(other, input as Asked<'change'>)
        return { ...(await ask('change', input as Asked<'change'>)), welcome }
      }) as typeof ask,
    })
    const id = await spoiling.open({ kind: 'direct', title: '', people: [{ user_id: two.userId, capacity: 'member' }], own_capacity: 'member', scope_id: null, beneficiary_id: null })
    expect(office.welcomes).toHaveLength(1)
    const watching = keeperOf(two, { onForked })
    await watching.joinWelcomed()
    expect(office.welcomes).toEqual([])
    await watching.send(id, 'Here all the same', [])
    await spoiling.read(id)
    const { messages } = await spoiler.worker.answer('readMessages', { room_id: id, before_seq: null, limit: 30 })
    expect(messages.map((message) => message.text)).toEqual(['Here all the same'])
    expect(onForked).not.toHaveBeenCalled()
  })

  it('comes into a conversation whose invitation belongs to another one', async () => {
    const spoiler = await TestDevice.added(office.server)
    office.devices.push(spoiler)
    const ask = office.askFor(spoiler)
    const spoiling = keeperOf(spoiler, {
      ask: (async (name, input) => {
        if (name !== 'change') return ask(name, input)
        const elsewhere = await spoiler.startRoom()
        const { welcome } = await spoiler.worker.answer('change', { ...(input as Asked<'change'>), room_id: elsewhere })
        return { ...(await ask('change', input as Asked<'change'>)), welcome }
      }) as typeof ask,
    })
    const id = await spoiling.open({ kind: 'direct', title: '', people: [{ user_id: two.userId, capacity: 'member' }], own_capacity: 'member', scope_id: null, beneficiary_id: null })
    await two.followLog()
    await theirs.joinWelcomed()
    expect(office.welcomes).toEqual([])
    await theirs.send(id, 'Here all the same', [])
    await spoiling.read(id)
    const { messages } = await spoiler.worker.answer('readMessages', { room_id: id, before_seq: null, limit: 30 })
    expect(messages.map((message) => message.text)).toEqual(['Here all the same'])
  })

  it('says so when the server shows this browser less than others saw', async () => {
    const ask = office.askFor(two)
    const watching = roomKeeper({
      api: office.apiFor(two),
      ask: (async (name, input) => (name === 'take' ? { problem: 'needs_log', last_seq: 0 } : ask(name, input))) as typeof ask,
      deviceId: two.deviceId,
      userId: two.userId,
      followLog: () => two.followLog(),
      onForked: () => undefined,
    })
    const error = await watching.read(roomId).catch((reason: unknown) => reason)
    expect(codeOf(error)).toBe('needs_log')
    expect((error as Error).message).toContain('does not show this browser')
  })

  it('asks for what came in between when a live message leaves a gap', async () => {
    await mine.send(roomId, 'One', [])
    await mine.send(roomId, 'Two', [])
    const newest = office.server.room(roomId).envelopes.at(-1)
    expect(newest).toBeDefined()
    if (newest) await theirs.receive(roomId, [newest])
    expect(await read(two)).toEqual(['One', 'Two'])
  })

  it('does not try for ever when the room is closed to writing', async () => {
    office.before.set('sendMessage', () => {
      throw new OutdatedRecordError('Nobody can write here now.', { code: 'room_frozen' })
    })
    await expect(mine.send(roomId, 'Hello?', [])).rejects.toMatchObject({ code: 'room_frozen' })
    expect(office.calls.filter((name) => name === 'sendMessage')).toHaveLength(1)
  })
})

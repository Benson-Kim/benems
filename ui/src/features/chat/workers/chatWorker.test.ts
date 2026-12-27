// @vitest-environment node
import { beforeEach, describe, expect, it } from 'vitest'
import { fromBase64, toBase64, uint32, uint64, join, utf8, uuidBytes } from '../model/bytes'
import type { CallKeyMessage } from '../model/workerProtocol'
import { jpeg, talking, TestDevice, TestServer } from './testing'

type Setting = Awaited<ReturnType<typeof talking>>

describe('a conversation between two devices', () => {
  let at: Setting
  beforeEach(async () => {
    at = await talking()
  })

  it('carries messages both ways and keeps them for later', async () => {
    const { one, two, roomId } = at
    await one.say(roomId, 'Good morning 🌍')
    const heard = await two.sync(roomId)
    expect(heard.problem).toBeNull()
    expect(heard.messages.map((message) => message.text)).toEqual(['Good morning 🌍'])
    expect(heard.messages[0].sender_user_id).toBe(one.userId)
    await two.say(roomId, 'Good morning to you')
    await one.sync(roomId)
    await one.restart()
    const kept = await one.worker.answer('readMessages', { room_id: roomId, before_seq: null, limit: 20 })
    expect(kept.messages.map((message) => message.text)).toEqual(['Good morning 🌍', 'Good morning to you'])
  })

  it('takes a third device in and one out, and the one out reads nothing new', async () => {
    const { server, one, two, roomId } = at
    const three = await TestDevice.added(server)
    await one.change(roomId, [await three.onePackage()])
    await three.join(roomId)
    await two.followLog()
    expect((await two.sync(roomId)).problem).toBeNull()
    await two.change(roomId, [], [2])
    await two.say(roomId, 'Only the two of us')
    expect((await three.sync(roomId)).problem).toBe('removed')
    await one.sync(roomId)
    expect((await one.worker.answer('readMessages', { room_id: roomId, before_seq: null, limit: 5 })).messages.at(-1)?.text).toBe('Only the two of us')
  })

  it('asks for the key log before it lets in a device the log does not name yet', async () => {
    const { server, one, two, roomId } = at
    const three = await TestDevice.added(server)
    await one.change(roomId, [await three.onePackage()])
    expect((await two.sync(roomId)).problem).toBe('needs_log')
    await two.followLog()
    expect((await two.sync(roomId)).problem).toBeNull()
  })

  it('refuses a message whose sender is not who the server says', async () => {
    const { server, one, two, roomId } = at
    const envelope = await one.say(roomId, 'From me')
    server.room(roomId).envelopes[envelope.seq - 1] = { ...envelope, sender_user_id: two.userId }
    const [message] = (await two.sync(roomId)).messages
    expect(message.text).toBe('')
    expect(message.refused).toBe('This message is not what its sender wrote.')
  })

  it.each([
    ['another commitment', { commitment: toBase64(new Uint8Array(32)) }],
    ['another id', { id: crypto.randomUUID() }],
    ['files the sender did not name', { attachment_ids: [crypto.randomUUID()] }],
  ])('refuses a message with %s', async (_, change) => {
    const { server, one, two, roomId } = at
    const envelope = await one.say(roomId, 'Exactly this')
    server.room(roomId).envelopes[envelope.seq - 1] = { ...envelope, ...change }
    expect((await two.sync(roomId)).messages[0].refused).toBe('This message is not what its sender wrote.')
  })

  it('halts when its store was put back to an earlier day, sends nothing, and joins again', async () => {
    const { server, one, two, roomId } = at
    const earlier = one.snapshot()
    await one.say(roomId, 'First')
    await one.restart(earlier)
    await expect(one.write(roomId, 'Too soon')).rejects.toMatchObject({ code: 'stale' })
    expect((await one.sync(roomId)).problem).toBe('rolled_back')
    await expect(one.write(roomId, 'Still halted')).rejects.toMatchObject({ code: 'halted' })
    const before = server.room(roomId).epoch
    await one.rejoin(roomId)
    expect(server.room(roomId).epoch).toBe(before + 1)
    await one.say(roomId, 'Back again')
    const heard = await two.sync(roomId)
    expect(heard.problem).toBeNull()
    expect(heard.messages.map((message) => message.text)).toEqual(['First', 'Back again'])
  })

  it('halts when what it stored about the room is damaged, and joins again', async () => {
    const { one, roomId } = at
    const damaged = one.snapshot()
    const room = damaged.get(`room:${roomId}`) as Uint8Array
    damaged.set(`room:${roomId}`, room.map((byte, place) => (place === 40 ? byte ^ 1 : byte)))
    await one.restart(damaged)
    expect(await one.worker.answer('standing', { room_id: roomId })).toMatchObject({ halted: true })
    expect((await one.sync(roomId)).problem).toBe('rolled_back')
    await one.rejoin(roomId)
    await one.say(roomId, 'Back again')
  })

  it('will not write to an epoch the server has left', async () => {
    const { server, one, two, roomId } = at
    await two.change(roomId)
    await expect(one.write(roomId, 'Late')).rejects.toMatchObject({ code: 'stale' })
    await one.sync(roomId)
    expect(server.room(roomId).epoch).toBe(2)
    await one.say(roomId, 'On time')
  })

  it('drops a change the server refused and follows the one it took', async () => {
    const { one, two, roomId } = at
    await one.worker.answer('change', { room_id: roomId, add: [], remove: [] })
    await two.change(roomId)
    await one.worker.answer('dropChange', { room_id: roomId })
    expect((await one.sync(roomId)).problem).toBeNull()
    await two.sync(roomId)
    await one.say(roomId, 'Together')
    expect((await two.sync(roomId)).messages[0].text).toBe('Together')
  })

  it('stops everywhere when a change goes with another key log than the server showed here', async () => {
    const { server, one, two, roomId } = at
    const elsewhere = await two.startRoom()
    const other = await server.splitAfter(2)
    await server.addEntry('device_enrolled', crypto.randomUUID(), crypto.randomUUID(), new Uint8Array(65))
    await one.say(roomId, 'Before the change')
    await one.change(roomId)
    await two.worker.answer('followLog', other.part(2))
    await expect(two.sync(roomId)).rejects.toMatchObject({ code: 'forked_log' })
    expect((await two.worker.answer('readMessages', { room_id: roomId, before_seq: null, limit: 5 })).messages.map((message) => message.text)).toEqual(['Before the change'])
    await two.restart()
    expect(await two.worker.answer('logPosition', null)).toMatchObject({ forked: true })
    for (const id of [roomId, elsewhere]) await expect(two.write(id, 'Hello')).rejects.toMatchObject({ code: 'forked_log' })
    // Believing the false list anew does not get past the change
    await two.worker.answer('startLogAgain', null)
    await two.worker.answer('followLog', other.part())
    await expect(two.sync(roomId)).rejects.toMatchObject({ code: 'forked_log' })
    // An honest list does
    await two.worker.answer('startLogAgain', null)
    await two.followLog()
    expect((await two.sync(roomId)).problem).toBeNull()
    await two.say(roomId, 'Together again')
  })

  it('stops everywhere when the description of a group goes with another key log than the server showed here', async () => {
    const { server, one, two, roomId } = at
    const id = await one.startRoom()
    await server.addEntry('device_enrolled', crypto.randomUUID(), crypto.randomUUID(), new Uint8Array(65).fill(4))
    await one.change(id, [await two.onePackage()])
    // Shown to one of them only, in place of the entry the other saw
    await two.worker.answer('followLog', await server.anotherPart(2))
    const joining = two.worker.answer('rejoin', { room_id: id, group_info: server.room(id).groupInfo })
    await expect(joining).rejects.toMatchObject({ code: 'forked_log' })
    expect(await two.worker.answer('standing', { room_id: id })).toBeNull()
    await expect(two.write(roomId, 'Hello')).rejects.toMatchObject({ code: 'forked_log' })
  })

  it('does not open an invitation that goes with another key log, and goes on everywhere else', async () => {
    const { server, one, two, roomId } = at
    const id = await one.startRoom()
    const other = await server.splitAfter(2)
    await server.addEntry('device_enrolled', crypto.randomUUID(), crypto.randomUUID(), new Uint8Array(65).fill(4))
    await Promise.all([one, two].map((device) => device.followLog()))
    const welcome = await one.spoiledInvitation(other, { room_id: id, add: [await two.onePackage()], remove: [] })
    await expect(two.accept(id, welcome)).rejects.toMatchObject({ code: 'not_found' })
    expect(await two.worker.answer('standing', { room_id: id })).toBeNull()
    expect(await two.worker.answer('logPosition', null)).toMatchObject({ forked: false })
    await two.say(roomId, 'This one goes on')
    expect((await one.sync(roomId)).messages.map((message) => message.text)).toEqual(['This one goes on'])
  })

  it.each(['a welcome', 'the description of the group'])('asks for the rest of the key log before it joins by %s', async (way) => {
    const server = new TestServer()
    const one = await TestDevice.added(server)
    const two = await TestDevice.added(server)
    const roomId = await one.startRoom()
    await server.addEntry('device_enrolled', crypto.randomUUID(), crypto.randomUUID(), new Uint8Array(65).fill(4))
    await one.change(roomId, [await two.onePackage()])
    const { groupInfo } = server.room(roomId)
    const join = () => (way === 'a welcome' ? two.accept(roomId) : two.worker.answer('rejoin', { room_id: roomId, group_info: groupInfo }))
    await expect(join()).rejects.toMatchObject({ code: 'needs_log' })
    await two.followLog()
    await expect(join()).resolves.toBeDefined()
  })

  it('takes a key log that ends earlier than before for another one, and starts again when told to', async () => {
    const { server, one, two } = at
    await one.worker.answer('acceptKeys', { user_id: two.userId, compared: null })
    await server.addEntry('device_enrolled', two.userId, crypto.randomUUID(), new Uint8Array(65).fill(7))
    await one.followLog()
    server.log.length = 2
    await expect(one.followLog()).rejects.toMatchObject({ code: 'forked_log' })
    expect(await one.worker.answer('startLogAgain', null)).toMatchObject({ kind: 'ready' })
    expect(await one.worker.answer('logPosition', null)).toEqual({ sequence: 0, forked: false })
    await one.followLog()
    expect(await one.worker.answer('logPosition', null)).toEqual({ sequence: 2, forked: false })
    // Whom this device knew is not forgotten with the log
    await server.addEntry('device_enrolled', two.userId, crypto.randomUUID(), new Uint8Array(65).fill(8))
    await one.followLog()
    expect(await one.worker.answer('peopleKeys', { user_ids: [two.userId] })).toMatchObject([{ standing: 'changed' }])
  })

  it('remembers a removed device when it reads the key log again', async () => {
    const { server, one, two, roomId } = at
    await server.addEntry('device_revoked', two.userId, two.deviceId, fromHexKey(server.log[1].public_key_hex))
    await one.followLog()
    server.log.length = 2
    await expect(one.followLog()).rejects.toMatchObject({ code: 'forked_log' })
    await one.worker.answer('startLogAgain', null)
    await one.followLog()
    await expect(one.write(roomId, 'To a stolen phone')).rejects.toMatchObject({ code: 'stranger' })
    expect(await one.worker.answer('peopleKeys', { user_ids: [two.userId] })).toMatchObject([{ standing: 'none' }])
    await one.restart()
    await one.sync(roomId)
    await expect(one.write(roomId, 'To a stolen phone')).rejects.toMatchObject({ code: 'stranger' })
  })

  it('writes nothing while the key log leaves out a device that could read it', async () => {
    const { server, one, two, roomId } = at
    server.log.length = 1
    await expect(one.followLog()).rejects.toMatchObject({ code: 'forked_log' })
    await one.worker.answer('startLogAgain', null)
    await one.followLog()
    const written = one.worker.answer('write', { room_id: roomId, server_epoch: 1, people: [one.userId, two.userId], is_direct: true, text: 'To whom?', files: [] })
    await expect(written).rejects.toMatchObject({ code: 'stranger', message: expect.stringContaining('not in the list') })
  })

  it('writes nothing after a newer invitation until it has read to the end again', async () => {
    const { server, one, two, roomId } = at
    await one.change(roomId, [], [1])
    await one.say(roomId, 'Without you')
    await one.change(roomId, [await two.onePackage()])
    const { envelopes } = server.room(roomId)
    // The live connection gave it only the newest, so it missed that it was taken out
    expect(await two.worker.answer('take', { room_id: roomId, asked_after: 1, items: envelopes.slice(-1), is_all: false })).toMatchObject({ problem: 'behind' })
    await two.accept(roomId)
    await expect(two.write(roomId, 'Too early')).rejects.toMatchObject({ code: 'stale' })
    await two.sync(roomId)
    await two.say(roomId, 'Now')
  })

  it('refuses a rewritten key log entry', async () => {
    const { server, one } = at
    const part = server.part()
    part.items[0] = { ...part.items[0], entry_hash: toBase64(new Uint8Array(32)) }
    await expect(one.worker.answer('followLog', part)).rejects.toMatchObject({ code: 'forked_log' })
  })

  it('finds words in messages, and stores none of them readable', async () => {
    const { one, two, roomId } = at
    await one.say(roomId, 'The scholarship committee meets on Thursday')
    await two.sync(roomId)
    expect((await two.worker.answer('search', { text: 'schol' })).map((message) => message.text)).toEqual(['The scholarship committee meets on Thursday'])
    expect(await two.worker.answer('search', { text: 'friday' })).toEqual([])
    const stored = [...two.words.items.values(), ...two.main.items.values()].filter((value) => value instanceof Uint8Array)
    const text = stored.map((value) => new TextDecoder('latin1').decode(value)).join('')
    expect(text).not.toContain('scholarship')
  })

  it('finds words again after its word list was wiped at sign-out', async () => {
    const { one, two, roomId } = at
    await one.say(roomId, 'The bus leaves at seven')
    await two.sync(roomId)
    two.words.items.clear()
    await two.restart()
    expect(await two.worker.answer('search', { text: 'leaves' })).toHaveLength(1)
    expect(two.words.items.size).toBeGreaterThan(0)
  })

  it('shows both people the same safety number, and warns when a device is added', async () => {
    const { server, one, two } = at
    const ownView = await one.worker.answer('safetyNumber', { user_id: two.userId })
    const theirView = await two.worker.answer('safetyNumber', { user_id: one.userId })
    expect(ownView.groups).toEqual(theirView.groups)
    expect(ownView.groups).toHaveLength(12)
    await one.worker.answer('acceptKeys', { user_id: two.userId, compared: ownView.groups })
    expect(await one.worker.answer('peopleKeys', { user_ids: [two.userId] })).toEqual([{ user_id: two.userId, standing: 'same', verified: true, must_accept: false }])
    await server.addEntry('device_enrolled', two.userId, crypto.randomUUID(), new Uint8Array(65).fill(7))
    await one.followLog()
    expect(await one.worker.answer('peopleKeys', { user_ids: [two.userId] })).toEqual([{ user_id: two.userId, standing: 'changed', verified: false, must_accept: true }])
  })

  it('does not take a number as compared when a device came in the meantime', async () => {
    const { server, one, two } = at
    const { groups } = await one.worker.answer('safetyNumber', { user_id: two.userId })
    await server.addEntry('device_enrolled', two.userId, crypto.randomUUID(), new Uint8Array(65).fill(7))
    await one.followLog()
    await expect(one.worker.answer('acceptKeys', { user_id: two.userId, compared: groups })).rejects.toMatchObject({ code: 'stale' })
    expect(await one.worker.answer('peopleKeys', { user_ids: [two.userId] })).toMatchObject([{ verified: false }])
  })

  it('writes nothing to someone whose keys were compared and have changed, until they are accepted', async () => {
    const { server, one, two, roomId } = at
    const { groups } = await one.worker.answer('safetyNumber', { user_id: two.userId })
    await one.worker.answer('acceptKeys', { user_id: two.userId, compared: groups })
    await one.say(roomId, 'To the device I know')
    const unknown = await TestDevice.added(server, two.userId)
    await unknown.rejoin(roomId)
    await one.followLog()
    await one.sync(roomId)
    await expect(one.write(roomId, 'To whom?')).rejects.toMatchObject({ code: 'keys_changed' })
    expect(await one.worker.answer('peopleKeys', { user_ids: [two.userId] })).toMatchObject([{ standing: 'changed', must_accept: true }])
    await one.worker.answer('acceptKeys', { user_id: two.userId, compared: null })
    await one.say(roomId, 'To both of them')
    expect((await unknown.sync(roomId)).messages.map((message) => message.text)).toEqual(['To both of them'])
  })

  it('marks who came and who left, from what the group itself says', async () => {
    const { server, one, two, roomId } = at
    const notes = async (device: TestDevice) => (await device.worker.answer('readMessages', { room_id: roomId, before_seq: null, limit: 30 })).notes
    const changes = (device: TestDevice) => notes(device).then((all) => all.map(({ joined, left, added_device, removed_device }) => ({ joined, left, added_device, removed_device })))
    const nothing = { joined: [], left: [], added_device: [], removed_device: [] }
    expect(await changes(two)).toEqual([])
    const three = await TestDevice.added(server)
    const second = await TestDevice.added(server, two.userId)
    await one.change(roomId, [await three.onePackage(), await second.onePackage()])
    await one.say(roomId, 'Welcome')
    await one.change(roomId, [], [2])
    await one.change(roomId, [], [3])
    await two.followLog()
    await two.sync(roomId)
    // Coming back with the same device changes nobody's place
    await two.rejoin(roomId)
    await one.sync(roomId)
    const expected = [
      { ...nothing, joined: [three.userId], added_device: [two.userId] },
      { ...nothing, left: [three.userId] },
      { ...nothing, removed_device: [two.userId] },
    ]
    expect(await changes(two)).toEqual(expected)
    expect(await changes(one)).toEqual([{ ...nothing, joined: [two.userId] }, ...expected])
  })

  it('shows who came while a device was away and had to join anew', async () => {
    const { server, one, two, roomId } = at
    const three = await TestDevice.added(server)
    await one.change(roomId, [await three.onePackage()])
    await two.rejoin(roomId)
    const { notes } = await two.worker.answer('readMessages', { room_id: roomId, before_seq: null, limit: 30 })
    expect(notes).toMatchObject([{ joined: [three.userId], left: [] }])
  })

  it('writes nothing to a third person in a conversation between two', async () => {
    const { server, one, two, roomId } = at
    const three = await TestDevice.added(server)
    await one.change(roomId, [await three.onePackage()])
    const asked = { room_id: roomId, server_epoch: server.room(roomId).epoch, people: [two.userId, three.userId], text: 'Between us', files: [] }
    await expect(one.worker.answer('write', { ...asked, is_direct: true })).rejects.toMatchObject({ code: 'stranger' })
    await expect(one.worker.answer('write', { ...asked, is_direct: false })).resolves.toBeDefined()
  })

  it('writes nothing while somebody who is not listed holds a place in the group', async () => {
    const { server, one, two, roomId } = at
    const stranger = await TestDevice.added(server)
    await stranger.rejoin(roomId)
    await one.followLog()
    expect((await one.sync(roomId)).problem).toBeNull()
    const asked = { room_id: roomId, server_epoch: server.room(roomId).epoch, is_direct: false, text: 'Only for two', files: [] }
    await expect(one.worker.answer('write', { ...asked, people: [one.userId, two.userId] })).rejects.toMatchObject({ code: 'stranger' })
    await expect(one.worker.answer('write', { ...asked, people: [one.userId, two.userId, stranger.userId] })).resolves.toMatchObject({ commitment: expect.any(String) })
  })

  it('lets in no key of somebody else, and none of a removed device', async () => {
    const { server, one, two, roomId } = at
    const three = await TestDevice.added(server)
    const offered = await three.onePackage()
    await one.followLog()
    await expect(one.worker.answer('change', { room_id: roomId, add: [{ ...offered, user_id: two.userId }], remove: [] })).rejects.toMatchObject({ code: 'stranger' })
    const { public_key_hex } = server.log[2]
    await server.addEntry('device_revoked', three.userId, three.deviceId, fromHexKey(public_key_hex))
    await one.followLog()
    await expect(one.worker.answer('change', { room_id: roomId, add: [offered], remove: [] })).rejects.toMatchObject({ code: 'stale' })
  })

  it('writes nothing while a removed device still holds its place', async () => {
    const { server, one, two, roomId } = at
    await server.addEntry('device_revoked', two.userId, two.deviceId, fromHexKey(server.log[1].public_key_hex))
    await one.followLog()
    await expect(one.write(roomId, 'Not to a stolen phone')).rejects.toMatchObject({ code: 'stranger' })
  })

  it('does not follow a room into another group', async () => {
    const { server, one, two, roomId } = at
    const other = await two.startRoom()
    await expect(one.worker.answer('rejoin', { room_id: roomId, group_info: server.room(other).groupInfo })).rejects.toMatchObject({ code: 'other_group' })
    await one.say(roomId, 'Still here')
    expect((await two.sync(roomId)).messages[0].text).toBe('Still here')
  })

  it('goes on to earlier messages past one that is damaged', async () => {
    const { one, roomId } = at
    for (const text of ['One', 'Two', 'Three']) await one.say(roomId, text)
    one.main.items.set(`message:${roomId}:000000000004`, new Uint8Array(40))
    const newest = await one.worker.answer('readMessages', { room_id: roomId, before_seq: null, limit: 2 })
    expect(newest.messages.map((message) => message.text)).toEqual(['Two'])
    expect(newest.last_seq).toBe(4)
    const earlier = await one.worker.answer('readMessages', { room_id: roomId, before_seq: newest.before_seq, limit: 2 })
    expect(earlier.messages.map((message) => message.text)).toEqual(['One'])
    expect(earlier.before_seq).toBeNull()
  })

  it.each([
    ['its first two letters', 'ho'],
    ['more letters than are filed', 'housekeepingstaff'],
  ])('finds a word by %s', async (_, text) => {
    const { one, roomId } = at
    await one.say(roomId, 'The housekeepingstaffroom is open')
    await one.say(roomId, 'The housekeepingstore is closed')
    expect((await one.worker.answer('search', { text })).map((message) => message.text)).toContain('The housekeepingstaffroom is open')
    expect(await one.worker.answer('search', { text: 'housekeepingstairs' })).toEqual([])
  })

  it('carries a file, opens it for the recipient only, and refuses changed bytes', async () => {
    const { one, two, roomId } = at
    const picture = jpeg()
    const sealed = await one.worker.answer('sealFile', { bytes: picture })
    const attachment_id = crypto.randomUUID()
    const { seq } = await one.say(roomId, '', [{ handle: sealed.handle, attachment_id }])
    const [message] = (await two.sync(roomId)).messages
    expect(message.files).toEqual([attachment_id])
    const asked = { room_id: roomId, seq, attachment_id }
    const opened = await two.worker.answer('openFile', { ...asked, ciphertext: sealed.ciphertext })
    expect(opened).toEqual({ type: 'image/jpeg', bytes: picture })
    const changed = sealed.ciphertext.map((byte, place) => (place === 3 ? byte ^ 1 : byte))
    await expect(two.worker.answer('openFile', { ...asked, ciphertext: changed })).rejects.toMatchObject({ code: 'unsafe_file' })
  })

  it('proves a message it received', async () => {
    const { one, two, roomId } = at
    const envelope = await one.say(roomId, 'Meet me alone')
    await two.sync(roomId)
    const proof = await two.worker.answer('proveMessage', { room_id: roomId, seq: envelope.seq })
    expect(proof.envelope_id).toBe(envelope.id)
    expect(proof.message).toMatchObject({ room_id: roomId, sender_user_id: one.userId, text: 'Meet me alone' })
    expect(fromBase64(proof.franking_key)).toHaveLength(32)
  })

  it('backs messages up under a code that opens nothing for anybody else', async () => {
    const { one, two, roomId } = at
    await one.say(roomId, 'Keep this')
    await two.worker.answer('acceptKeys', { user_id: one.userId, compared: null })
    await two.sync(roomId)
    const { code, backup } = await two.worker.answer('makeBackup', null)
    await expect(one.worker.answer('openBackup', { code, backup })).rejects.toMatchObject({ code: 'wrong_code' })
    two.main.items.delete(`message:${roomId}:000000000002`)
    await expect(two.worker.answer('openBackup', { code: code.replace(/^./, (letter) => (letter === 'A' ? 'B' : 'A')), backup })).rejects.toMatchObject({ code: 'wrong_code' })
    expect(await two.worker.answer('openBackup', { code: code.toLowerCase().replaceAll('-', ' '), backup })).toEqual({ messages: 1 })
    expect((await two.worker.answer('readMessages', { room_id: roomId, before_seq: null, limit: 5 })).messages[0].text).toBe('Keep this')
  })

  it.each(['another', 'a shorter'])('opens no backup when the server shows %s key log than this person saw before, and says that it is the server', async (which) => {
    const { server, two } = at
    const other = await server.splitAfter(2)
    await server.addEntry('device_enrolled', crypto.randomUUID(), crypto.randomUUID(), new Uint8Array(65).fill(4))
    await two.followLog()
    const { code, backup } = await two.worker.answer('makeBackup', null)
    await two.worker.answer('startLogAgain', null)
    await two.worker.answer('followLog', which === 'another' ? other.part() : { ...other.part(), head_sequence: 2, head_hash: other.log[1].entry_hash, items: other.log.slice(0, 2) })
    await expect(two.worker.answer('openBackup', { code, backup })).rejects.toMatchObject({ code: 'other_log', message: expect.stringContaining('The server shows another list') })
  })

  it('gives both devices the same call key over a port, and the page never sees it', async () => {
    const { one, two, roomId } = at
    const call_session_id = crypto.randomUUID()
    const heard = await Promise.all(
      [one, two].map(async (device) => {
        const { port1, port2 } = new MessageChannel()
        const message = new Promise<CallKeyMessage>((resolve) => {
          port2.onmessage = (event) => resolve(event.data)
        })
        device.worker.bindCallMediaPort(port1)
        expect(await device.worker.answer('shareCallKey', { room_id: roomId, call_session_id, rejoin_seq: 0, server_epoch: 1, people: [one.userId, two.userId], is_direct: true })).toBeNull()
        const got = await message
        port1.close()
        return got
      }),
    )
    expect(heard[0].sas).toHaveLength(6)
    expect(heard[0].sas).toEqual(heard[1].sas)
    expect(heard[0].key.extractable).toBe(false)
    expect(heard.map((one) => one.own_leaf)).toEqual([0, 1])
    expect(heard[0].members).toEqual([one, two].map((device, leaf_index) => ({ leaf_index, user_id: device.userId, device_id: device.deviceId })))
    expect(heard[1].members).toEqual(heard[0].members)
    const context = join(uuidBytes(roomId), uuidBytes(call_session_id), uint64(1), uint32(0))
    expect(context).toHaveLength(44)
    const bits = await Promise.all(
      heard.map(({ key }) => crypto.subtle.deriveBits({ name: 'HKDF', hash: 'SHA-256', salt: new Uint8Array(), info: utf8('test') }, key, 256)),
    )
    expect(new Uint8Array(bits[0])).toEqual(new Uint8Array(bits[1]))
  })

  it('gives no call key while a stranger or a changed key could use it', async () => {
    const { server, one, two, roomId } = at
    const { port1, port2 } = new MessageChannel()
    const heard: unknown[] = []
    port2.onmessage = (event) => heard.push(event.data)
    one.worker.bindCallMediaPort(port1)
    const share = (people: string[], epoch = 1) =>
      one.worker.answer('shareCallKey', { room_id: roomId, call_session_id: crypto.randomUUID(), rejoin_seq: 0, server_epoch: epoch, people, is_direct: true })
    await expect(share([one.userId])).rejects.toMatchObject({ code: 'stranger' })
    await expect(share([one.userId, two.userId], 2)).rejects.toMatchObject({ code: 'stale' })
    const { groups } = await one.worker.answer('safetyNumber', { user_id: two.userId })
    await one.worker.answer('acceptKeys', { user_id: two.userId, compared: groups })
    await server.addEntry('device_enrolled', two.userId, crypto.randomUUID(), new Uint8Array(65).fill(7))
    await one.followLog()
    await expect(share([one.userId, two.userId])).rejects.toMatchObject({ code: 'keys_changed' })
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(heard).toEqual([])
    port1.close()
  })
})

const fromHexKey = (text: string) => Uint8Array.from(text.match(/../g) ?? [], (pair) => Number.parseInt(pair, 16))

describe('a device', () => {
  it('invited with its reusable key is told to refresh its keys', async () => {
    const server = new TestServer()
    const one = await TestDevice.added(server)
    const two = await TestDevice.added(server)
    const roomId = await one.startRoom()
    const { last_resort } = await two.worker.answer('makeKeyPackages', { count: 0, last_resort: true })
    await one.change(roomId, [{ package: last_resort ?? '', device_id: two.deviceId, user_id: two.userId }])
    expect(await two.join(roomId)).toEqual({ epoch: 1, refresh_soon: true })
    await two.change(roomId)
    expect((await one.sync(roomId)).problem).toBeNull()
  })

  it('with a passkey keeps the secret out of its store and opens only with it', async () => {
    const server = new TestServer()
    const device = new TestDevice(server)
    await device.worker.answer('open', { user_id: device.userId, take_over: false })
    const draft = await device.worker.answer('draftDevice', { user_id: device.userId })
    const secret = crypto.getRandomValues(new Uint8Array(32))
    const given = secret.slice()
    await device.worker.answer('keepDevice', { passkey: { secret: given, credential_id: utf8('a passkey') } })
    expect(given).toEqual(new Uint8Array(32))

    const keys: CryptoKey[] = []
    const walk = (value: unknown) => {
      if (value instanceof CryptoKey) keys.push(value)
      else if (value instanceof Uint8Array) expect(toBase64(value)).not.toContain(toBase64(secret).slice(0, 40))
      else if (typeof value === 'object' && value !== null) Object.values(value).forEach(walk)
    }
    device.main.items.forEach(walk)
    expect(keys.map((key) => [key.type, key.algorithm.name, key.extractable])).toEqual([['private', 'ECDSA', false]])

    await device.restart()
    await expect(device.worker.answer('logPosition', null)).rejects.toMatchObject({ code: 'locked' })
    await expect(device.worker.answer('unlock', { secret: new Uint8Array(32).fill(1) })).rejects.toMatchObject({ code: 'wrong_passkey' })
    expect(await device.worker.answer('unlock', { secret: secret.slice() })).toMatchObject({ kind: 'ready', device_id: draft.device_id, with_passkey: true })
  })
})

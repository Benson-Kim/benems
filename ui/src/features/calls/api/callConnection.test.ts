// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { OutdatedRecordError, UserFacingError } from '@/lib/errors'
import type { CryptoStanding } from '../model/mediaProtocol'
import { UNTRUSTED } from '../model/words'
import { callConnection, type CallConnection, type ConnectionTools } from './callConnection'
import type { MediaHandlers, MediaPerson, Source } from './media'
import type { Call, CallPerson } from './types'

const DEVICE = 'device-0'
const person = (change: Partial<CallPerson> = {}): CallPerson => ({
  id: 'p-0', user_id: 'user-0', name: 'Amani Test', device_id: DEVICE, leaf_index: 0, role: 'participant', state: 'admitted', hand_raised: false, is_muted_by_host: false, is_on_stage: false, joined_at: '', ...change,
})
const aCall = (change: Partial<Call> = {}): Call => ({
  id: 'call', room_id: 'room', kind: 'committee_meeting', state: 'live', topic: '', created_by: 'user-1', scheduled_for: null, started_at: null, is_recorded: false, version: 1, encryption_mode: 'sframe_e2ee', is_locked: false, waiting_room_enabled: false, camera_allowed: true, screen_share_allowed: true, stage_mode: false, required_min_mls_epoch: 0, paused_until: null, ended_at: null, ended_reason: null, me: person(), people: [], recording: null, ...change,
})
const RECORDED = aCall({ kind: 'board_governance', encryption_mode: 'board_governance_recorded', is_recorded: true })
const state = (version: number, change: { state?: string; required_min_mls_epoch?: number } = {}) => JSON.stringify({ version, state: 'live', required_min_mls_epoch: 0, stage_mode: false, ...change })

/** The server, the conversation, the worker and the media server as one device meets them. */
function setting() {
  const at = {
    call: aCall(),
    epoch: 1,
    loss: 0,
    seq: 0,
    refusals: [] as Error[],
    allowed: new Set<Source>(['microphone', 'camera', 'screen']) as Set<Source> | null,
    others: [] as MediaPerson[],
    order: [] as string[],
    handlers: null as MediaHandlers | null,
    standing: null as ((standing: CryptoStanding) => void) | null,
    stopped: null as (() => void) | null,
    changed: null as ((roomId: string | null) => void) | null,
    connect: vi.fn<(url: string, token: string) => Promise<void>>(() => Promise.resolve()),
    setOn: vi.fn<(source: Source, isOn: boolean) => Promise<void>>(() => Promise.resolve()),
    setSoundOnly: vi.fn<(isSoundOnly: boolean) => Promise<void>>(() => Promise.resolve()),
    begin: vi.fn<(seq: number) => Promise<void>>(() => Promise.resolve()),
    require: vi.fn<(epoch: number) => void>(),
    silence: vi.fn<(isSilent: boolean) => void>(),
    refresh: vi.fn(() => {
      at.epoch += 1
      return Promise.resolve()
    }),
    clearOut: vi.fn(() => Promise.resolve()),
    shared: [] as number[],
    keyRefusal: null as Error | null,
    isForked: false,
    chatChanged: null as (() => void) | null,
  }
  const tools: ConnectionTools = {
    api: {
      get: () => Promise.resolve(at.call),
      join: vi.fn(() => Promise.resolve(at.call)),
      createToken: vi.fn(() => {
        const refused = at.refusals.shift()
        if (refused) return Promise.reject(refused)
        at.seq += 1
        return Promise.resolve({ url: 'wss://rtc.localhost', token: `token-${at.seq - 1}`, expires_at: '', epoch: at.epoch, rejoin_seq: at.seq - 1, leaf_index: 0, is_audio_only: false })
      }),
      leave: vi.fn(() => Promise.resolve()),
      answerRecording: vi.fn(() => Promise.resolve(at.call)),
    },
    chat: {
      ask: (() => Promise.resolve({ epoch: at.epoch, last_seq: 0, halted: false })) as unknown as ConnectionTools['chat']['ask'],
      bindCallMediaPort: () => undefined,
      watch: (watcher) => {
        at.changed = watcher
        return () => {
          at.changed = null
        }
      },
      readRoom: () => Promise.resolve(0),
      snapshot: () => ({ phase: { kind: 'ready', deviceId: DEVICE, withPasskey: true }, isLive: true, isForked: at.isForked }),
      subscribe: (listener) => {
        at.chatChanged = listener
        return () => {
          at.chatChanged = null
        }
      },
      rooms: () => ({
        refresh: at.refresh,
        clearOut: at.clearOut,
        shareCallKeys: (_roomId, _callId, missing) => {
          if (at.keyRefusal) return Promise.reject(at.keyRefusal)
          at.shared.push(...missing(at.epoch))
          return Promise.resolve(at.epoch)
        },
      }),
    },
    crypto: vi.fn((_id, _givePort, { onStanding, onStopped }) => {
      at.standing = onStanding
      at.stopped = onStopped
      return { begin: at.begin, require: at.require, silence: at.silence, protectSender: () => undefined, protectReceiver: () => undefined, end: vi.fn() }
    }),
    media: vi.fn(({ handlers }) => {
      at.handlers = handlers
      return Promise.resolve({
        connect: at.connect,
        roomState: () => state(at.call.version, { state: at.call.state }),
        people: () => at.others,
        streams: () => [],
        allowed: () => at.allowed,
        setOn: at.setOn,
        isSending: (source: Source) => at.setOn.mock.calls.findLast(([asked]) => asked === source)?.[1] ?? false,
        isOpen: (source: Source) => at.setOn.mock.calls.findLast(([asked]) => asked === source)?.[1] ?? false,
        setSoundOnly: at.setSoundOnly,
        measureLoss: () => Promise.resolve(at.loss),
        canPlaySound: () => true,
        playSound: () => Promise.resolve(),
        end: () => Promise.resolve(),
      })
    }),
    deviceId: DEVICE,
    isProtected: true,
    onChanged: () => undefined,
    random: () => 0,
  }
  return { at, tools }
}

let made: ReturnType<typeof setting>
const switchedOn = () => made.at.setOn.mock.calls.filter(([, isOn]) => isOn).map(([source]) => source)
let connection: CallConnection
const phase = () => connection.snapshot().phase.kind
const pass = (ms = 0) => vi.advanceTimersByTimeAsync(ms)
const enter = async (wanted = { microphone: true, camera: true }) => {
  void connection.join(wanted, false)
  await pass()
}

beforeEach(() => {
  vi.useFakeTimers()
  made = setting()
  connection = callConnection('call', 'room', made.tools)
})
afterEach(async () => {
  await connection.leave()
  vi.useRealTimers()
})

it('counts frames under the new connection before it opens, then sends what was chosen', async () => {
  await enter()
  expect(phase()).toBe('inside')
  expect(made.at.begin).toHaveBeenCalledWith(0)
  expect(made.at.begin.mock.invocationCallOrder[0]).toBeLessThan(made.at.connect.mock.invocationCallOrder[0])
  expect(switchedOn()).toEqual(['microphone', 'camera'])
})

it('waits until the server lets the person in', async () => {
  made.at.call = aCall({ me: person({ state: 'waiting_room' }) })
  await enter()
  expect(phase()).toBe('waiting')
  expect(made.tools.api.createToken).not.toHaveBeenCalled()
  made.at.call = aCall()
  made.at.changed?.('room')
  await pass()
  expect(phase()).toBe('inside')
})

it('opens a lost connection again only with a new token and new keys', async () => {
  await enter()
  made.at.handlers?.onLost()
  expect(phase()).toBe('reconnecting')
  await pass(1000)
  expect(phase()).toBe('inside')
  expect(made.at.connect.mock.calls.map(([, token]) => token)).toEqual(['token-0', 'token-1'])
  expect(made.at.begin.mock.calls).toEqual([[0], [1]])
})

it('starts over when the worker that seals its frames is gone', async () => {
  await enter()
  made.at.stopped?.()
  await pass(1000)
  expect(phase()).toBe('inside')
  expect(made.tools.crypto).toHaveBeenCalledTimes(2)
})

it('gives up after a while when the call cannot be reached', async () => {
  made.at.refusals = Array.from({ length: 11 }, () => new UserFacingError('Calls cannot be reached right now.', { retryable: true, code: 'calls_unavailable' }))
  await enter()
  await pass(10 * 60_000)
  expect(connection.snapshot().phase).toEqual({ kind: 'failed', message: 'Calls cannot be reached right now.' })
})

describe('when someone was taken out', () => {
  const removed = async (role: CallPerson['role']) => {
    made.at.call = aCall({ me: person({ role }) })
    await enter()
    made.at.handlers?.onRoomState(state(2, { required_min_mls_epoch: 2 }))
    expect(made.at.require).toHaveBeenLastCalledWith(2)
    made.at.standing?.({ epoch: 1, is_held: true, sas: null, device_count: 2 })
    expect(connection.snapshot().isHeld).toBe(true)
    await pass()
  }

  it('a host changes the keys at once', async () => {
    await removed('host')
    expect(made.at.refresh).toHaveBeenCalledOnce()
    expect(made.at.epoch).toBe(2)
  })

  it('others leave that to a host for a moment, and do it when nobody did', async () => {
    await removed('participant')
    await pass(1900)
    expect(made.at.refresh).not.toHaveBeenCalled()
    await pass(200)
    expect(made.at.refresh).toHaveBeenCalledOnce()
  })

  it('others only follow when a host did it', async () => {
    await removed('participant')
    made.at.epoch = 2
    await pass(6000)
    expect(made.at.refresh).not.toHaveBeenCalled()
  })

  it('a token that is refused for old keys is asked for again after they changed', async () => {
    made.at.call = aCall({ me: person({ role: 'host' }), required_min_mls_epoch: 2 })
    made.at.refusals = [new OutdatedRecordError('It continues once its keys have changed.', { code: 'call_rekey_required' })]
    await enter()
    expect(made.at.refresh).toHaveBeenCalledOnce()
    expect(phase()).toBe('inside')
  })

  it('takes devices out of the encryption when the conversation asks for that first', async () => {
    made.at.refusals = [new OutdatedRecordError('Someone must be taken out first.', { code: 'member_removal_commit_required' })]
    await enter()
    expect(made.at.clearOut).toHaveBeenCalledWith('room')
    expect(phase()).toBe('inside')
  })
})

describe('when this device gives no keys for the conversation', () => {
  const CHANGED = new UserFacingError('Someone you compared numbers with has a new device.', { code: 'keys_changed' })

  it('does not join, and says why at once', async () => {
    made.at.keyRefusal = CHANGED
    await enter()
    expect(connection.snapshot().phase).toEqual({ kind: 'failed', message: CHANGED.message })
    expect(made.tools.media).not.toHaveBeenCalled()
    expect(made.tools.api.leave).toHaveBeenCalledWith('call', DEVICE)
  })

  it('tries again when the conversation had only moved on', async () => {
    made.at.keyRefusal = new UserFacingError('This device has to read the conversation first.', { code: 'stale' })
    await enter()
    made.at.keyRefusal = null
    await pass(2000)
    expect(phase()).toBe('inside')
  })

  it('says so during a call until it gives them again', async () => {
    await enter()
    made.at.keyRefusal = CHANGED
    made.at.changed?.('room')
    await pass()
    expect(connection.snapshot()).toMatchObject({ phase: { kind: 'inside' }, problem: expect.stringContaining('may still hear you') as string })
    made.at.keyRefusal = null
    made.at.changed?.('room')
    await pass()
    expect(connection.snapshot().problem).toBeNull()
  })

  it('does not say that nothing is sent when the server shows too few device keys', async () => {
    await enter()
    made.at.keyRefusal = new UserFacingError('Nothing is sent from here.', { code: 'needs_log' })
    made.at.changed?.('room')
    await pass()
    expect(connection.snapshot().isOn.microphone).toBe(true)
    expect(connection.snapshot().problem).toMatch(/every device key.*may still hear you/)
  })

  it('still helps to change them when someone was taken out', async () => {
    made.at.call = aCall({ me: person({ role: 'host' }) })
    await enter()
    made.at.keyRefusal = CHANGED
    made.at.call = aCall({ version: 2, required_min_mls_epoch: 2, me: person({ role: 'host' }) })
    made.at.changed?.('room')
    await pass()
    expect(made.at.refresh).toHaveBeenCalledOnce()
  })
})

describe('when nobody can say who holds the keys', () => {
  const NOTHING = { microphone: false, camera: false, screen: false }
  const fork = async (isForked: boolean) => {
    made.at.isForked = isForked
    made.at.chatChanged?.()
    await pass()
  }

  it('sends nothing once the server showed two lists of device keys', async () => {
    await enter()
    made.at.setOn.mockClear()
    await fork(true)
    expect(made.at.silence).toHaveBeenLastCalledWith(true)
    expect(made.at.setOn.mock.calls).toEqual(expect.arrayContaining([['microphone', false], ['camera', false]]))
    expect(connection.snapshot()).toMatchObject({ distrust: UNTRUSTED.forked_log, isOn: NOTHING })
    await connection.switch('microphone', true)
    expect(switchedOn()).toEqual([])
  })

  it('does not say that others may still hear this device', async () => {
    await enter()
    made.at.keyRefusal = new UserFacingError('Someone you compared numbers with has a new device.', { code: 'keys_changed' })
    made.at.changed?.('room')
    await pass()
    await fork(true)
    expect(connection.snapshot()).toMatchObject({ distrust: UNTRUSTED.forked_log, problem: null })
    await fork(false)
    expect(connection.snapshot().distrust).toBe(UNTRUSTED.forked_log)
    expect(connection.snapshot().problem).toMatch(/Accept it under Messages first\.$/)
  })

  it('stays silent when a pause ends meanwhile, and paused when the lists are one again', async () => {
    await enter()
    await fork(true)
    made.at.handlers?.onRoomState(state(2, { state: 'safeguarding_paused' }))
    made.at.handlers?.onRoomState(state(3))
    expect(made.at.silence).toHaveBeenLastCalledWith(true)
    made.at.handlers?.onRoomState(state(4, { state: 'safeguarding_paused' }))
    made.at.call = aCall({ version: 4, state: 'safeguarding_paused' })
    await fork(false)
    expect(connection.snapshot()).toMatchObject({ distrust: null, isPaused: true })
    expect(made.at.silence).toHaveBeenLastCalledWith(true)
  })

  it('goes on only after the keys were handed over again, with everything off', async () => {
    await enter()
    await fork(true)
    made.at.keyRefusal = new UserFacingError('This device has to read the conversation first.', { code: 'stale' })
    await fork(false)
    expect(connection.snapshot().distrust).toBe(UNTRUSTED.forked_log)
    made.at.keyRefusal = null
    made.at.shared = []
    made.at.changed?.('room')
    await pass()
    expect(made.at.shared).toContain(0)
    expect(connection.snapshot()).toMatchObject({ distrust: null, isOn: NOTHING, wasSilenced: true })
    expect(made.at.silence).toHaveBeenLastCalledWith(false)
  })

  it('sends nothing while someone who is not listed could listen', async () => {
    await enter()
    made.at.epoch += 1
    made.at.keyRefusal = new UserFacingError('Someone who is not listed here could read this. Nothing was sent.', { code: 'stranger' })
    made.at.changed?.('room')
    await pass()
    expect(connection.snapshot()).toMatchObject({ distrust: UNTRUSTED.stranger, isOn: NOTHING })
    expect(made.at.silence).toHaveBeenLastCalledWith(true)
  })

  it('does not hold up a meeting that is not encrypted', async () => {
    made.at.call = RECORDED
    connection = callConnection('call', 'room', { ...made.tools, isProtected: false })
    await enter()
    await fork(true)
    expect(connection.snapshot()).toMatchObject({ distrust: null, isOn: { microphone: true } })
  })
})

it('does not go back to an older state of the call', async () => {
  await enter()
  made.at.handlers?.onRoomState(state(5, { state: 'safeguarding_paused' }))
  made.at.handlers?.onRoomState(state(4))
  expect(connection.snapshot().isPaused).toBe(true)
  made.at.handlers?.onRoomState(state(6))
  expect(connection.snapshot().isPaused).toBe(false)
})

it.each(['rights first', 'state first'])('sends nothing by itself after a pause, with the news of the %s', async (order) => {
  await enter()
  made.at.setOn.mockClear()
  const rights = (allowed: Set<Source> | null) => () => {
    made.at.allowed = allowed
    made.at.handlers?.onAllowed()
  }
  const news = [rights(null), () => made.at.handlers?.onRoomState(state(2, { state: 'safeguarding_paused' }))]
  for (const tell of order === 'rights first' ? news : news.reverse()) tell()
  made.at.handlers?.onRoomState(state(3))
  rights(new Set(['microphone', 'camera', 'screen']))()
  await pass()
  expect(switchedOn()).toEqual([])
  expect(connection.snapshot()).toMatchObject({ wasSilenced: true, isOn: { microphone: false, camera: false } })
})

it('keeps a pause it already knew of when a new worker starts', async () => {
  await enter()
  made.at.handlers?.onRoomState(state(2, { state: 'safeguarding_paused' }))
  made.at.call = aCall({ version: 2, state: 'safeguarding_paused' })
  made.at.silence.mockClear()
  made.at.stopped?.()
  await pass(1000)
  expect(made.tools.crypto).toHaveBeenCalledTimes(2)
  expect(made.at.silence).toHaveBeenLastCalledWith(true)
})

it('drops the connection when something cannot be switched off', async () => {
  await enter()
  made.at.setOn.mockRejectedValueOnce(new Error('It does not answer.'))
  await connection.switch('microphone', false)
  expect(phase()).toBe('reconnecting')
  await pass(1000)
  expect(phase()).toBe('inside')
  expect(connection.snapshot().isOn.microphone).toBe(false)
})

it('says which device leaves', async () => {
  await enter()
  await connection.leave()
  expect(made.tools.api.leave).toHaveBeenCalledWith('call', DEVICE)
})

it('keeps a choice made while it connects again', async () => {
  await enter({ microphone: false, camera: false })
  made.at.handlers?.onLost()
  await connection.switch('microphone', true)
  await connection.switch('screen', true)
  await pass(1000)
  expect(phase()).toBe('inside')
  expect(switchedOn()).toEqual(['microphone'])
})

it('mutes itself when the server says that a host did', async () => {
  await enter()
  made.at.setOn.mockClear()
  made.at.call = aCall({ version: 2, me: person({ is_muted_by_host: true }) })
  made.at.changed?.('room')
  await pass()
  expect(made.at.setOn.mock.calls).toEqual([['microphone', false]])
})

describe('when the person goes on with another device', () => {
  const ELSEWHERE = { kind: 'over', message: 'You joined this call on another device.' }
  const moved = () => {
    made.at.call = aCall({ me: person({ device_id: 'device-9', state: 'connected' }) })
    made.at.refusals = [new UserFacingError('You are not in this call.', { code: 'not_admitted' })]
  }

  it('does not take the call back when it is disconnected before it knows', async () => {
    await enter()
    moved()
    made.at.handlers?.onLost()
    await pass(60_000)
    expect(connection.snapshot().phase).toEqual(ELSEWHERE)
    expect(made.tools.api.join).toHaveBeenCalledOnce()
    expect(made.tools.api.leave).not.toHaveBeenCalled()
  })

  it('does not take it back either when only its token is refused', async () => {
    moved()
    vi.mocked(made.tools.api.join).mockResolvedValueOnce(aCall())
    await enter()
    await pass(60_000)
    expect(connection.snapshot().phase).toEqual(ELSEWHERE)
    expect(made.tools.api.join).toHaveBeenCalledOnce()
  })

  it('does not take it back while it cannot find out who holds it', async () => {
    moved()
    vi.mocked(made.tools.api.join).mockResolvedValueOnce(aCall())
    vi.spyOn(made.tools.api, 'get').mockRejectedValueOnce(new Error('Offline.'))
    made.at.refusals.push(...made.at.refusals)
    await enter()
    await pass(60_000)
    expect(connection.snapshot().phase).toEqual(ELSEWHERE)
    expect(made.tools.api.join).toHaveBeenCalledOnce()
  })

  it('does ask for its place again when nobody holds it', async () => {
    await enter()
    made.at.refusals = [new UserFacingError('You are not in this call.', { code: 'not_admitted' })]
    made.at.handlers?.onLost()
    await pass(10_000)
    expect(phase()).toBe('inside')
    expect(made.tools.api.join).toHaveBeenCalledTimes(2)
  })
})

it('does not count as inside when its worker stopped while the connection opened', async () => {
  made.at.connect.mockImplementationOnce(() => {
    made.at.stopped?.()
    return Promise.resolve()
  })
  await enter()
  expect(phase()).toBe('joining')
  await pass(5000)
  expect(phase()).toBe('inside')
  expect(made.tools.crypto).toHaveBeenCalledTimes(2)
})

it('leaves the microphone off after a host muted it, also when the host allows it again', async () => {
  await enter()
  made.at.setOn.mockClear()
  made.at.allowed = new Set(['camera'])
  made.at.handlers?.onAllowed()
  made.at.allowed = new Set(['microphone', 'camera'])
  made.at.handlers?.onAllowed()
  await pass()
  expect(connection.snapshot().isOn).toMatchObject({ microphone: false, camera: true })
  expect(switchedOn()).not.toContain('microphone')
})

it('sends only sound on a poor line, and the camera again on a better one', async () => {
  await enter()
  made.at.loss = 0.2
  await pass(6000)
  expect(connection.snapshot()).toMatchObject({ isSoundOnly: true, isOn: { camera: true } })
  expect(made.at.setSoundOnly).toHaveBeenLastCalledWith(true)
  made.at.loss = 0
  await pass(17_000)
  expect(connection.snapshot().isSoundOnly).toBe(false)
  expect(made.at.setSoundOnly).toHaveBeenLastCalledWith(false)
})

it('asks for the keys of each connection somebody sends on', async () => {
  await enter()
  made.at.shared.length = 0
  made.at.others = [{ identity: 'user-1:device-1', isLocal: false, rejoinSeq: 3, isSpeaking: false, isMuted: false, quality: 'good' }]
  made.at.handlers?.onPeople()
  await pass()
  expect(made.at.shared).toContain(3)
  made.at.shared.length = 0
  made.at.epoch = 2
  made.at.changed?.('room')
  await pass()
  expect(made.at.shared).toEqual([0, 3])
})

it('opens nothing without a worker, even when it stops just before it is needed', async () => {
  const rooms = made.tools.chat.rooms()
  vi.spyOn(rooms, 'shareCallKeys').mockImplementationOnce((_roomId, _callId, missing) => {
    made.at.stopped?.()
    missing(made.at.epoch)
    return Promise.resolve(made.at.epoch)
  })
  made.tools.chat.rooms = () => rooms
  await enter()
  await pass(5000)
  expect(phase()).toBe('inside')
  expect(vi.mocked(made.tools.media).mock.calls.map(([{ crypto }]) => crypto)).not.toContain(null)
  expect(made.tools.crypto).toHaveBeenCalledTimes(2)
})

describe('when the server says that an encrypted call is a recorded one', () => {
  it('leaves instead of sending anything that is not sealed', async () => {
    await enter()
    made.at.call = RECORDED
    made.at.changed?.('room')
    await pass()
    expect(connection.snapshot().phase).toMatchObject({ kind: 'over', message: expect.stringContaining('changed how this call is protected') })
    made.at.handlers?.onLost()
    await pass(60_000)
    expect(made.tools.media).toHaveBeenCalledOnce()
  })

  it('does not even ask for a token when it says so on joining', async () => {
    made.at.call = RECORDED
    await enter()
    expect(phase()).toBe('over')
    expect(made.tools.api.createToken).not.toHaveBeenCalled()
  })
})

it('uses no worker for a meeting that is recorded, and gives the answer before it asks for a token', async () => {
  made.at.call = RECORDED
  connection = callConnection('call', 'room', { ...made.tools, isProtected: false })
  void connection.join({ microphone: true, camera: false }, true)
  vi.useRealTimers()
  await vi.waitFor(() => expect(phase()).toBe('inside'))
  expect(made.tools.crypto).not.toHaveBeenCalled()
  expect(made.tools.media).toHaveBeenCalledWith(expect.objectContaining({ crypto: null }))
  const [[, answer]] = vi.mocked(made.tools.api.answerRecording).mock.calls
  expect(answer).toMatchObject({ action: 'GRANTED', client_attestation_sha256: expect.stringMatching(/^[0-9a-f]{64}$/) })
})

it('stops when the person was taken out, and says so', async () => {
  await enter()
  made.at.call = aCall({ me: person({ state: 'kicked' }) })
  made.at.changed?.('room')
  await pass()
  expect(connection.snapshot().phase).toEqual({ kind: 'over', message: 'You were taken out of this call.' })
  made.at.handlers?.onLost()
  await pass(60_000)
  expect(made.at.connect).toHaveBeenCalledOnce()
})

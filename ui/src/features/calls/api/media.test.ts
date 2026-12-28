// @vitest-environment node
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { MediaCrypto } from '../workerBridge'
import { callConnection } from './callConnection'
import { openMedia, type Media, type MediaHandlers } from './media'
import type { Call } from './types'

type Listener = (...given: never[]) => void

class Emitter {
  readonly #listeners = new Map<string, Listener[]>()
  on(event: string, listener: Listener) {
    this.#listeners.set(event, [...(this.#listeners.get(event) ?? []), listener])
    return this
  }
  emit(event: string, ...given: unknown[]) {
    for (const listener of this.#listeners.get(event) ?? []) listener(...(given as never[]))
  }
}

const kit = vi.hoisted(() => ({ room: null as unknown, question: null as Promise<void> | null, limit: () => Promise.resolve() }))

/** Behaves as the library does: a camera is muted and not taken away, unmuting it opens the camera again, and both are told. */
class FakePublication {
  isMuted = false
  readonly track: { kind: string; sender: unknown; stop: () => void }
  readonly videoTrack = { setPublishingQuality: () => undefined }
  readonly source: string
  readonly trackSid: string
  readonly #tell: (event: string) => void
  constructor(source: string, tell: (event: string, publication: FakePublication) => void) {
    this.source = source
    this.#tell = (event) => tell(event, this)
    this.trackSid = source
    this.track = { kind: source === 'microphone' ? 'audio' : 'video', sender: { getParameters: () => ({ encodings: [{}] }), setParameters: () => kit.limit(), replaceTrack: vi.fn(() => Promise.resolve()) }, stop: vi.fn() }
  }
  #set(isMuted: boolean) {
    if (isMuted !== this.isMuted) {
      this.isMuted = isMuted
      this.#tell(isMuted ? 'trackMuted' : 'trackUnmuted')
    }
    return Promise.resolve()
  }
  mute = () => this.#set(true)
  unmute = () => this.#set(false)
}

class FakeRoom extends Emitter {
  readonly published = new Map<string, FakePublication>()
  readonly remoteParticipants = new Map()
  readonly metadata = undefined
  readonly canPlaybackAudio = true
  readonly localParticipant: Emitter & object
  constructor(options: { encryption?: { e2eeManager: { setup(room: unknown): void } } }) {
    super()
    kit.room = this
    const { published } = this
    const setOn = async (source: string, isOn: boolean) => {
      const known = published.get(source)
      if (known) {
        if (isOn) await known.unmute()
        else if (source === 'screen_share') this.unpublish(source)
        else await known.mute()
        return
      }
      if (!isOn) return
      await kit.question
      const made = new FakePublication(source, (event, publication) => this.emit(event, publication, this.localParticipant))
      this.localParticipant.emit('localSenderCreated', made.track.sender, made.track)
      published.set(source, made)
    }
    this.localParticipant = Object.assign(new Emitter(), {
      identity: 'user-0:device-0',
      isLocal: true,
      permissions: { canPublish: true, canSubscribe: true, canPublishSources: ['camera', 'microphone', 'screen_share'] },
      getTrackPublication: (source: string) => published.get(source),
      getTrackPublications: () => [...published.values()],
      setMicrophoneEnabled: (isOn: boolean) => setOn('microphone', isOn),
      setCameraEnabled: (isOn: boolean) => setOn('camera', isOn),
      setScreenShareEnabled: (isOn: boolean) => setOn('screen_share', isOn),
    })
    options.encryption?.e2eeManager.setup(this)
  }
  setE2EEEnabled = () => Promise.resolve()
  connect = () => Promise.resolve()
  disconnect = () => Promise.resolve()
  unpublish(source: string) {
    const gone = this.published.get(source)
    this.published.delete(source)
    this.emit('localTrackUnpublished', gone, this.localParticipant)
  }
  /** What the others get from this device now. */
  sent = () => [...this.published.values()].filter((one) => !one.isMuted).map((one) => one.source)
}

vi.mock('livekit-client', () => {
  const size = { width: 1, height: 1, resolution: {} }
  class VideoPreset {}
  return {
    setLogLevel: () => undefined,
    Room: FakeRoom,
    VideoPreset,
    VideoPresets: { h180: size, h360: size, h540: size, h1080: size },
    VideoQuality: { LOW: 0, HIGH: 2 },
    Track: { Source: { Microphone: 'microphone', Camera: 'camera', ScreenShare: 'screen_share' }, Kind: { Video: 'video', Audio: 'audio' }, sourceFromProto: (source: string) => source },
  }
})

const crypto = {
  begin: () => Promise.resolve(),
  require: vi.fn(),
  silence: vi.fn(),
  protectSender: vi.fn(),
  protectReceiver: vi.fn(),
  end: vi.fn(),
} satisfies MediaCrypto

const CALL = { id: 'call', room_id: 'room', state: 'live', encryption_mode: 'sframe_e2ee', version: 1, required_min_mls_epoch: 0, people: [], me: { device_id: 'device-0', state: 'connected', role: 'participant' } } as unknown as Call
const pass = (ms = 0) => vi.advanceTimersByTimeAsync(ms)
const room = () => kit.room as FakeRoom
let loss = 0

/** The real connection and the real media, over a stand-in for the library alone. */
function setting() {
  let handlers: MediaHandlers | null = null
  const connection = callConnection('call', 'room', {
    api: {
      get: () => Promise.resolve(CALL),
      join: () => Promise.resolve(CALL),
      createToken: () => Promise.resolve({ url: 'wss://rtc.localhost', token: '', expires_at: '', epoch: 1, rejoin_seq: 0, leaf_index: 0, is_audio_only: false }),
      leave: () => Promise.resolve(),
      answerRecording: () => Promise.resolve(CALL),
    },
    chat: {
      ask: (() => Promise.resolve({ epoch: 1, last_seq: 0, halted: false })) as never,
      bindCallMediaPort: () => undefined,
      watch: () => () => undefined,
      readRoom: () => Promise.resolve(0),
      snapshot: () => ({ phase: { kind: 'ready', deviceId: 'device-0', withPasskey: true }, isLive: true, isForked: false }),
      subscribe: () => () => undefined,
      rooms: () => ({ refresh: () => Promise.resolve(), clearOut: () => Promise.resolve(), shareCallKeys: () => Promise.resolve(1) }),
    },
    crypto: () => crypto,
    media: async (options): Promise<Media> => {
      ;({ handlers } = options)
      return { ...(await openMedia(options)), measureLoss: () => Promise.resolve(loss) }
    },
    deviceId: 'device-0',
    isProtected: true,
    onChanged: () => undefined,
    random: () => 0,
  })
  const enter = async (wanted: { microphone: boolean; camera: boolean }) => {
    void connection.join(wanted, false)
    // The library is loaded on joining, which takes real time
    await vi.waitFor(() => expect(connection.snapshot().phase.kind).toBe('inside'))
    await pass()
  }
  return { connection, enter, roomSays: (state: string, version: number) => handlers?.onRoomState(JSON.stringify({ version, state, required_min_mls_epoch: 0, stage_mode: false })) }
}

let made: ReturnType<typeof setting>
beforeEach(() => {
  vi.useFakeTimers()
  loss = 0
  kit.question = null
  kit.limit = () => Promise.resolve()
  made = setting()
})
afterEach(async () => {
  await made.connection.leave()
  vi.useRealTimers()
  vi.clearAllMocks()
})

const throughAPoorLine = async () => {
  loss = 0.2
  await pass(6000)
  expect(made.connection.snapshot().isSoundOnly).toBe(true)
  loss = 0
  await pass(17_000)
  expect(made.connection.snapshot().isSoundOnly).toBe(false)
}

it.each(['before', 'during'])('leaves a camera off that was switched off %s a poor line', async (moment) => {
  await made.enter({ microphone: true, camera: true })
  expect(room().sent()).toEqual(['microphone', 'camera'])
  if (moment === 'before') await made.connection.switch('camera', false)
  loss = 0.2
  await pass(6000)
  if (moment === 'during') await made.connection.switch('camera', false)
  await throughAPoorLine()
  expect(room().sent()).toEqual(['microphone'])
  expect(made.connection.snapshot().isOn.camera).toBe(false)
})

it('sends the camera and the screen again after a poor line when they are still on', async () => {
  await made.enter({ microphone: false, camera: true })
  await made.connection.switch('screen', true)
  loss = 0.2
  await pass(6000)
  expect(room().sent()).toEqual([])
  await throughAPoorLine()
  expect(room().sent()).toEqual(['camera', 'screen_share'])
})

it('sends nothing when the browser’s question is answered after the person changed their mind', async () => {
  let allow = () => undefined as void
  kit.question = new Promise((resolve) => {
    allow = resolve
  })
  await made.enter({ microphone: true, camera: false })
  void made.connection.switch('microphone', false)
  await pass(11_000)
  allow()
  await pass()
  expect(room().published.has('microphone')).toBe(true)
  expect(room().sent()).toEqual([])
})

it('goes silent on a pause though the media server still allows everything, and stays so until the person speaks', async () => {
  await made.enter({ microphone: true, camera: true })
  made.roomSays('safeguarding_paused', 2)
  expect(crypto.silence).toHaveBeenLastCalledWith(true)
  await pass()
  expect(room().sent()).toEqual([])
  made.roomSays('live', 3)
  expect(crypto.silence).toHaveBeenLastCalledWith(false)
  await pass()
  expect(room().sent()).toEqual([])
  expect(made.connection.snapshot().wasSilenced).toBe(true)
  await made.connection.switch('microphone', true)
  expect(room().sent()).toEqual(['microphone'])
  expect(made.connection.snapshot().wasSilenced).toBe(false)
})

it('leads everything it sends and gets through the worker, and drops what cannot be', async () => {
  await made.enter({ microphone: true, camera: true })
  await made.connection.switch('screen', true)
  expect(crypto.protectSender.mock.calls.map(([, kind]) => kind as string)).toEqual(['audio', 'video', 'video'])

  const heard = { setSubscribed: vi.fn() }
  const receiver = {}
  room().emit('trackSubscribed', { kind: 'audio', receiver }, heard, { identity: 'user-1:device-1' })
  expect(crypto.protectReceiver).toHaveBeenLastCalledWith(receiver, 'audio', 'user-1:device-1')
  room().emit('trackSubscribed', { kind: 'audio' }, heard, { identity: 'user-1:device-1' })
  expect(heard.setSubscribed).toHaveBeenCalledWith(false)

  crypto.protectSender.mockImplementationOnce(() => {
    throw new Error('The worker is gone.')
  })
  const sender = { replaceTrack: vi.fn(() => Promise.resolve()) }
  expect(() => room().localParticipant.emit('localSenderCreated', sender, { kind: 'video' })).toThrow('The worker is gone.')
  expect(sender.replaceTrack).toHaveBeenCalledWith(null)
})

it('switches a camera off again that the media server opened', async () => {
  await made.enter({ microphone: true, camera: true })
  await made.connection.switch('camera', false)
  await room().published.get('camera')?.unmute()
  await pass()
  expect(room().sent()).toEqual(['microphone'])
  expect(made.connection.snapshot()).toMatchObject({ isOn: { camera: false }, problem: null })
})

it.each(['microphone', 'camera'] as const)('says so when the %s goes off by itself', async (source) => {
  await made.enter({ microphone: true, camera: true })
  await room().published.get(source)?.mute()
  await pass()
  expect(made.connection.snapshot().isOn[source]).toBe(false)
  expect(made.connection.snapshot().problem).toContain(`Your ${source} went off`)
  await made.connection.switch(source, true)
  expect(room().sent()).toContain(source)
  expect(made.connection.snapshot().problem).toBeNull()
})

it('does not blame the microphone when a pause silenced it', async () => {
  await made.enter({ microphone: true, camera: false })
  await room().published.get('microphone')?.mute()
  made.roomSays('safeguarding_paused', 2)
  await pass()
  expect(made.connection.snapshot()).toMatchObject({ isPaused: true, problem: null })
})

it('knows without a word that sharing was stopped in the browser’s own bar', async () => {
  await made.enter({ microphone: false, camera: false })
  await made.connection.switch('screen', true)
  room().unpublish('screen_share')
  await pass()
  expect(made.connection.snapshot()).toMatchObject({ isOn: { screen: false }, problem: null })
})

it('knows it on a poor line too, and does not ask for a screen again by itself', async () => {
  await made.enter({ microphone: false, camera: false })
  await made.connection.switch('screen', true)
  loss = 0.2
  await pass(6000)
  expect(made.connection.snapshot()).toMatchObject({ isSoundOnly: true, isOn: { screen: true } })
  room().unpublish('screen_share')
  await pass()
  expect(made.connection.snapshot()).toMatchObject({ isOn: { screen: false }, problem: null })
})

it('closes a camera that is switched off, even if the library is just opening it again', async () => {
  await made.enter({ microphone: false, camera: true })
  await made.connection.switch('camera', false)
  expect(room().published.get('camera')?.track.stop).toHaveBeenCalled()
})

it('stops the camera on a poor line though the browser refuses to limit the sound', async () => {
  await made.enter({ microphone: true, camera: true })
  kit.limit = () => Promise.reject(new Error('Refused.'))
  loss = 0.2
  await pass(6000)
  expect(made.connection.snapshot().isSoundOnly).toBe(true)
  expect(room().sent()).toEqual(['microphone'])
})

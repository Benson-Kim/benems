import type { BaseE2EEManager, LocalTrackPublication, Participant, RemoteTrackPublication, Room, RoomOptions, TrackPublication } from 'livekit-client'
import { lossMeter } from '../model/network'
import { readRejoinSeq } from '../model/roomState'
import type { MediaCrypto } from '../workerBridge'

export type Source = 'microphone' | 'camera' | 'screen'
export type LineQuality = 'good' | 'poor' | 'lost' | 'unknown'

/** One picture or sound of the call, ready to be shown. */
export interface Stream {
  id: string
  /** `user:device`, as the server names whoever is in the call. */
  identity: string
  source: Source | 'screen_sound'
  isLocal: boolean
  attach(element: HTMLMediaElement): () => void
}

export interface MediaPerson {
  identity: string
  isLocal: boolean
  rejoinSeq: number | null
  isSpeaking: boolean
  isMuted: boolean
  quality: LineQuality
}

export interface MediaHandlers {
  onRoomState(text: string): void
  /** Who is there, or what they send, changed. */
  onPeople(): void
  /** The server changed what this person may do. */
  onAllowed(): void
  /** Something of this device went on or off: because it was asked to, or by the media server, the browser or a cable. */
  onSwitched(source: Source): void
  /** The connection is gone. This side never opens it again by itself. */
  onLost(): void
}

export interface Media {
  connect(url: string, token: string): Promise<void>
  roomState(): string | undefined
  people(): MediaPerson[]
  streams(): Stream[]
  /** Null while the server allows nothing at all, not even to listen. */
  allowed(): ReadonlySet<Source> | null
  /** A screen that is on while there is only sound is held back, and not taken away. */
  setOn(source: Source, isOn: boolean): Promise<void>
  isSending(source: Source): boolean
  /** Also while it is held back. */
  isOpen(source: Source): boolean
  /** Takes sound alone and sends little of it. What this device shows is only switched by `setOn`. */
  setSoundOnly(isSoundOnly: boolean): Promise<void>
  measureLoss(): Promise<number>
  /** False while the browser waits for a click before it plays sound. */
  canPlaySound(): boolean
  playSound(): Promise<void>
  end(): Promise<void>
}

export interface MediaOptions {
  /** Null for a meeting that is recorded, which is not end-to-end encrypted. */
  crypto: MediaCrypto | null
  handlers: MediaHandlers
}

const SPEECH = 32_000
const SPEECH_ALONE = 20_000
/** All that one person sends stays under 1.5 megabits a second: sound, and the camera's three sizes or the screen with its smallest. */
const CAMERA_SMALL = 120_000
const CAMERA_MIDDLE = 330_000
const CAMERA_LARGE = 900_000
const SCREEN = 1_200_000

/** Leads every frame through the worker. What is not a frame has no way to be sealed here and is refused. */
function protection(crypto: MediaCrypto): BaseE2EEManager {
  const statusListeners = new Set<(isEncrypted: boolean, participant: Participant) => void>()
  let room: Parameters<BaseE2EEManager['setup']>[0] | null = null
  const refuse = () => Promise.reject(new Error('Only sound and pictures are sent in a call.'))
  const manager = {
    isEnabled: true,
    isDataChannelEncryptionEnabled: true,
    setup: (opened: Parameters<BaseE2EEManager['setup']>[0]) => {
      if (room === opened) return
      room = opened
      opened.localParticipant.on('localSenderCreated', (sender, track) => {
        try {
          crypto.protectSender(sender, track.kind === 'audio' ? 'audio' : 'video')
        } catch (error) {
          void sender.replaceTrack(null)
          throw error
        }
      })
      opened.on('trackSubscribed', (track, publication, participant) => {
        try {
          if (!track.receiver) throw new Error('Nothing receives this track.')
          crypto.protectReceiver(track.receiver, track.kind === 'audio' ? 'audio' : 'video', participant.identity)
        } catch {
          publication.setSubscribed(false)
        }
      })
    },
    setupEngine: () => undefined,
    setParticipantCryptorEnabled: () => undefined,
    setLocalParticipantCryptorEnabled: (isOn: boolean) => {
      if (room) for (const listener of statusListeners) listener(isOn, room.localParticipant)
    },
    // The server's own fillers carry this. They are not sealed, so they are dropped like anything else that is not.
    setSifTrailer: () => undefined,
    encryptData: refuse,
    handleEncryptedData: refuse,
    on: (event: string, listener: never) => {
      if (event === 'participantEncryptionStatusChanged') statusListeners.add(listener)
      return manager
    },
    off: (event: string, listener: never) => {
      if (event === 'participantEncryptionStatusChanged') statusListeners.delete(listener)
      return manager
    },
  }
  return manager as unknown as BaseE2EEManager
}

const SOURCES: Record<string, Stream['source']> = { microphone: 'microphone', camera: 'camera', screen_share: 'screen', screen_share_audio: 'screen_sound' }
const QUALITIES: Record<string, LineQuality> = { excellent: 'good', good: 'good', poor: 'poor', lost: 'lost' }

/** Opens the library that talks to the media server only once somebody joins, because it is large. */
export async function openMedia({ crypto, handlers }: MediaOptions): Promise<Media> {
  const kit = await import('livekit-client')
  kit.setLogLevel('error')
  const { Source: KitSource, Kind } = kit.Track
  const { h180, h360, h540, h1080 } = kit.VideoPresets
  const smaller = (preset: typeof h180, maxBitrate: number, framerate: number) => new kit.VideoPreset(preset.width, preset.height, maxBitrate, framerate)

  const options: RoomOptions = {
    adaptiveStream: true,
    dynacast: true,
    // A connection gets a token, and with it keys, of its own. Mending an old one would go on with neither
    reconnectPolicy: { nextRetryDelayInMs: () => null },
    audioCaptureDefaults: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
    videoCaptureDefaults: { resolution: h540.resolution },
    publishDefaults: {
      videoCodec: 'vp8',
      backupCodec: false,
      videoEncoding: { maxBitrate: CAMERA_LARGE, maxFramerate: 24 },
      videoSimulcastLayers: [smaller(h180, CAMERA_SMALL, 15), smaller(h360, CAMERA_MIDDLE, 20)],
      screenShareEncoding: { maxBitrate: SCREEN, maxFramerate: 15 },
      screenShareSimulcastLayers: [],
      audioPreset: { maxBitrate: SPEECH },
      dtx: true,
      red: false,
      forceStereo: false,
    },
    ...(crypto ? { encryption: { e2eeManager: protection(crypto) } } : {}),
  }
  const room: Room = new kit.Room(options)
  const { localParticipant } = room
  const loss = lossMeter()
  /** The same track stays the same stream, so a picture on screen is not taken off and put back on every change. */
  const streams = new WeakMap<object, Stream>()
  let isSoundOnly = false
  let isOver = false

  const people = (): Participant[] => [localParticipant, ...room.remoteParticipants.values()]
  const own = (source: Source) =>
    localParticipant.getTrackPublication({ microphone: KitSource.Microphone, camera: KitSource.Camera, screen: KitSource.ScreenShare }[source]) as LocalTrackPublication | undefined
  const listenOnly = (publication: RemoteTrackPublication) => {
    if (publication.kind === Kind.Video) publication.setSubscribed(!isSoundOnly)
  }

  async function limitSpeech(): Promise<void> {
    const sender = own('microphone')?.track?.sender
    const parameters = sender?.getParameters()
    if (!sender || !parameters?.encodings?.length) return
    parameters.encodings[0].maxBitrate = isSoundOnly ? SPEECH_ALONE : SPEECH
    // Sound that takes more of the line than it should is better than none
    await sender.setParameters(parameters).catch(() => undefined)
  }

  /** The screen gets what the camera's larger sizes leave. */
  const limitCamera = () => own('camera')?.videoTrack?.setPublishingQuality(own('screen') ? kit.VideoQuality.LOW : kit.VideoQuality.HIGH)

  function switched(publication: TrackPublication, participant: Participant) {
    const source = SOURCES[publication.source]
    if (participant === localParticipant && source && source !== 'screen_sound') handlers.onSwitched(source)
  }

  room
    .on('roomMetadataChanged', handlers.onRoomState)
    .on('disconnected', () => {
      if (!isOver) handlers.onLost()
    })
    .on('participantPermissionsChanged', (_, participant) => {
      if (participant === localParticipant) handlers.onAllowed()
    })
    .on('trackPublished', listenOnly)
    .on('localTrackUnpublished', limitCamera)
    .on('localTrackUnpublished', switched)
    .on('trackMuted', switched)
    .on('trackUnmuted', switched)
  for (const event of [
    'participantConnected',
    'participantDisconnected',
    'participantMetadataChanged',
    'trackSubscribed',
    'trackUnsubscribed',
    'trackMuted',
    'trackUnmuted',
    'localTrackPublished',
    'localTrackUnpublished',
    'activeSpeakersChanged',
    'connectionQualityChanged',
    'audioPlaybackChanged',
  ] as const) {
    room.on(event, () => handlers.onPeople())
  }

  const shown = (participant: Participant, publication: TrackPublication): Stream[] => {
    const { track, source, trackSid, isMuted } = publication
    const name = SOURCES[source]
    if (!track || !name || isMuted) return []
    const known = streams.get(track)
    if (known) return [known]
    const stream: Stream = {
      id: trackSid,
      identity: participant.identity,
      source: name,
      isLocal: participant.isLocal,
      attach: (element) => {
        track.attach(element)
        return () => void track.detach(element)
      },
    }
    streams.set(track, stream)
    return [stream]
  }

  return {
    connect: async (url, token) => {
      if (crypto) await room.setE2EEEnabled(true)
      await room.connect(url, token, { maxRetries: 0 })
    },
    roomState: () => room.metadata,
    people: () =>
      people().map((participant) => ({
        identity: participant.identity,
        isLocal: participant.isLocal,
        rejoinSeq: readRejoinSeq(participant.metadata),
        isSpeaking: participant.isSpeaking,
        isMuted: !participant.isMicrophoneEnabled,
        quality: QUALITIES[participant.connectionQuality] ?? 'unknown',
      })),
    streams: () => people().flatMap((participant) => participant.getTrackPublications().flatMap((publication) => shown(participant, publication))),
    allowed: () => {
      const { permissions } = localParticipant
      if (!permissions || (!permissions.canPublish && !permissions.canSubscribe)) return null
      if (!permissions.canPublish) return new Set()
      const names = permissions.canPublishSources.map((source) => SOURCES[kit.Track.sourceFromProto(source)])
      return new Set(names.filter((name): name is Source => name !== undefined && name !== 'screen_sound'))
    },
    setOn: async (source, isOn) => {
      if (source === 'microphone') {
        await localParticipant.setMicrophoneEnabled(isOn)
        await limitSpeech()
      } else if (source === 'camera') {
        await localParticipant.setCameraEnabled(isOn)
        // The library may be opening it again for another device, and would leave it open
        if (!isOn) own('camera')?.track?.stop()
        limitCamera()
      } else if (isOn && isSoundOnly) {
        await own('screen')?.mute()
      } else {
        await localParticipant.setScreenShareEnabled(isOn, { resolution: h1080.resolution, contentHint: 'detail', selfBrowserSurface: 'exclude' })
        limitCamera()
      }
    },
    isSending: (source) => {
      const publication = own(source)
      return publication?.track !== undefined && !publication.isMuted
    },
    isOpen: (source) => own(source)?.track !== undefined,
    setSoundOnly: async (next) => {
      if (next === isSoundOnly) return
      isSoundOnly = next
      for (const participant of room.remoteParticipants.values()) participant.videoTrackPublications.forEach((one) => listenOnly(one as RemoteTrackPublication))
      await limitSpeech()
    },
    measureLoss: async () => {
      const tracks = people().flatMap((participant) => participant.getTrackPublications().map((publication) => publication.track))
      const reports = await Promise.all(tracks.map((track) => (track as { getRTCStatsReport?: () => Promise<RTCStatsReport | undefined> } | undefined)?.getRTCStatsReport?.()))
      return loss(reports.flatMap((report) => (report ? [[...report.values()]] : [])))
    },
    canPlaySound: () => room.canPlaybackAudio,
    playSound: () => room.startAudio(),
    end: async () => {
      isOver = true
      await room.disconnect()
    },
  }
}

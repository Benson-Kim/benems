import { UserFacingError } from '@/lib/errors'
import { getSignedInUserSnapshot } from '@/lib/session'
import { registerSessionTeardown } from '@/lib/sessionTeardown'
import { ConflictError, NotFoundError } from '@/lib/storeTypes'
import { askPasskey, type PasskeyAnswer } from '@/lib/webauthn'
import { toBase64 } from '../model/bytes'
import type { DeviceState, DraftDevice } from '../model/workerProtocol'
import { startBridge, type ChatBridge } from '../workerBridge'
import { chatApi, LOG_ENTRIES, type ChatApi } from './chatApi'
import { openLive, type Live } from './live'
import { codeOf, roomKeeper, type RoomKeeper } from './roomKeeper'
import type { Device } from './types'

/** Below this many one-time keys, new ones are made. */
const FEW_KEYS = 10
const NEW_KEYS = 20
const POLL_MS = 10_000
/** A signal can get lost on its way to the socket, and without a socket nothing tells of an invitation or a new device. */
const LOOK_ANYWAY_MS = 60_000
const SETTLE_MS = 2000
const UPKEEP_MS = 60 * 60_000

export type ChatPhase =
  | { kind: 'starting' }
  | { kind: 'none' }
  | { kind: 'elsewhere' }
  | { kind: 'locked' }
  | { kind: 'ready'; deviceId: string; withPasskey: boolean }
  /** The server no longer counts this browser among the person's devices. */
  | { kind: 'removed' }
  | { kind: 'ended' }
  | { kind: 'failed'; message: string }

export interface ChatSnapshot {
  phase: ChatPhase
  isLive: boolean
  isForked: boolean
  /** Rooms whose people saw another key log than this device. The others go on. */
  stopped: readonly string[]
}

export interface SessionTools {
  api: ChatApi
  bridge: (onEnded: () => void) => ChatBridge
  live: typeof openLive
  passkey: typeof askPasskey
}

const NO_SECRET = 'This passkey cannot protect conversations. Add a new passkey under “Security & MFA”, then use that one.'

export type ChatSession = ReturnType<typeof chatSession>

/** One person's conversations in this tab, from opening the device's store to the live connection. */
export function chatSession(userId: string, grantId: string, tools: SessionTools) {
  const { api } = tools
  let snapshot: ChatSnapshot = { phase: { kind: 'starting' }, isLive: false, isForked: false, stopped: [] }
  const listeners = new Set<() => void>()
  const watchers = new Set<(roomId: string | null) => void>()
  let locked: Extract<DeviceState, { kind: 'locked' }> | null = null
  let draft: { device: DraftDevice; proof: PasskeyAnswer | null } | null = null
  let rooms: RoomKeeper | null = null
  let live: Live | null = null
  let openRoom: string | null = null
  let catchingUp: ReturnType<typeof setTimeout> | undefined
  const timers: ReturnType<typeof setInterval>[] = []

  const show = (change: Partial<ChatSnapshot>) => {
    snapshot = { ...snapshot, ...change }
    for (const listener of listeners) listener()
  }
  const tell = (roomId: string | null) => {
    for (const watcher of watchers) watcher(roomId)
  }

  const bridge = tools.bridge(() => {
    stop()
    show({ phase: { kind: 'ended' }, isLive: false })
  })
  const { ask } = bridge

  function stop() {
    live?.end()
    live = null
    clearTimeout(catchingUp)
    for (const timer of timers.splice(0)) clearInterval(timer)
  }

  function onStopped(roomId: string, isStopped: boolean) {
    if (snapshot.stopped.includes(roomId) === isStopped) return
    show({ stopped: isStopped ? [...snapshot.stopped, roomId] : snapshot.stopped.filter((id) => id !== roomId) })
  }

  async function followLog(): Promise<void> {
    for (;;) {
      const { sequence, forked } = await ask('logPosition', null)
      if (forked) {
        show({ isForked: true })
        return
      }
      const part = await api.getKeyLog(sequence)
      await ask('followLog', { ...part, asked_after: sequence }).catch((error: unknown) => {
        if (codeOf(error) === 'forked_log') show({ isForked: true })
        throw error
      })
      if (part.items.length > 0) tell(null)
      if (part.items.length < LOG_ENTRIES) return
    }
  }

  /** Others need one of these keys to let this device into a conversation while it is away. */
  async function restock(own: Device): Promise<void> {
    const isShort = own.one_time_keys_left < FEW_KEYS
    if (!isShort && own.last_resort_used_at === null) return
    const made = await ask('makeKeyPackages', { count: isShort ? NEW_KEYS : 0, last_resort: true })
    await api.addKeyPackages(own.id, made.packages, made.last_resort)
  }

  /** Another browser removed this one. Its messages stay until somebody clears them, but nothing new and no list of words does. */
  async function endHere(): Promise<void> {
    stop()
    rooms = null
    show({ phase: { kind: 'removed' }, isLive: false })
    await ask('dropWords', null).catch(() => undefined)
  }

  async function checkStillOwn(deviceId: string): Promise<void> {
    const own = await ownDevice(deviceId)
    await (own ? restock(own) : endHere())
  }

  const ownDevice = async (deviceId: string) => (await api.listDevices()).find((device) => device.id === deviceId && device.revoked_at === null)

  function keeper(): RoomKeeper {
    if (!rooms) throw new UserFacingError('Unlock your conversations first.')
    return rooms
  }

  /** Joins what this device was invited to, reads what is new, and takes out devices that must go. */
  async function catchUp(): Promise<void> {
    const kept = keeper()
    await followLog()
    await kept.joinWelcomed()
    for (const room of await api.listRooms(null)) {
      const standing = await ask('standing', { room_id: room.id })
      const isBehind = !standing || standing.halted || standing.last_seq !== room.last_seq
      if (!isBehind && !room.needs_removal) continue
      // One room that cannot be read must not keep the others waiting. Opening it shows why.
      const done = await (room.needs_removal ? kept.clearOut(room.id) : kept.read(room.id)).then(
        () => true,
        () => false,
      )
      if (done) tell(room.id)
    }
  }

  const catchUpQuietly = () => void catchUp().catch(() => undefined)

  function catchUpSoon() {
    clearTimeout(catchingUp)
    catchingUp = setTimeout(catchUpQuietly, SETTLE_MS * (0.5 + Math.random()))
  }

  async function begin(state: DeviceState): Promise<void> {
    if (state.kind !== 'ready') {
      locked = state.kind === 'locked' ? state : null
      show({ phase: { kind: state.kind } })
      return
    }
    locked = null
    const deviceId = state.device_id
    const own = await ownDevice(deviceId)
    if (!own) {
      await endHere()
      return
    }
    await followLog().catch((error: unknown) => {
      // What was read before stays readable, under the warning
      if (codeOf(error) !== 'forked_log') throw error
    })
    rooms = roomKeeper({ api, ask, deviceId, userId, followLog, onForked: () => show({ isForked: true }), onStopped })
    show({ phase: { kind: 'ready', deviceId, withPasskey: state.with_passkey } })
    startWatching(deviceId)
    await restock(own).catch(() => undefined)
    catchUpQuietly()
  }

  function startWatching(deviceId: string) {
    stop()
    live = tools.live({
      deviceId,
      grantId,
      handlers: {
        onEnvelopes: (roomId, items) => {
          if (items.length === 0) {
            tell(roomId)
            return
          }
          keeper()
            .receive(roomId, items)
            .catch(() => undefined)
            .finally(() => tell(roomId))
        },
        onRoom: (roomId) => {
          tell(roomId)
          catchUpSoon()
        },
        onGone: tell,
        onLive: (isLive) => {
          show({ isLive })
          if (isLive) catchUpSoon()
        },
        // This request shows whether the sign-in ended too, and the app then handles that as it always does
        onAccessEnded: () => void checkStillOwn(deviceId).catch(() => undefined),
      },
    })
    const poll = () => {
      if (snapshot.isLive || document.visibilityState === 'hidden') return
      if (openRoom) {
        const roomId = openRoom
        void keeper()
          .read(roomId)
          .then(() => tell(roomId), () => undefined)
      }
      tell(null)
    }
    timers.push(setInterval(poll, POLL_MS))
    timers.push(
      setInterval(() => {
        if (document.visibilityState !== 'hidden') catchUpQuietly()
      }, LOOK_ANYWAY_MS),
    )
    timers.push(setInterval(() => void checkStillOwn(deviceId).catch(() => undefined), UPKEEP_MS))
  }

  const trying = async (work: () => Promise<void>) => {
    try {
      await work()
    } catch (error) {
      if (snapshot.phase.kind === 'ended') return
      show({ phase: { kind: 'failed', message: error instanceof UserFacingError ? error.message : 'Conversations could not be opened. Try again.' } })
    }
  }

  const open = (takeOver: boolean) => {
    show({ phase: { kind: 'starting' } })
    return trying(async () => begin(await ask('open', { user_id: userId, take_over: takeOver })))
  }

  async function register(label: string, device: DraftDevice, proof: PasskeyAnswer | null): Promise<void> {
    const passkey = proof && {
      credential_id: toBase64(proof.credentialId),
      signature: toBase64(proof.signature),
      authenticator_data: toBase64(proof.authenticatorData),
      client_data: toBase64(proof.clientData),
    }
    try {
      await api.createDevice({ id: device.device_id, public_key: toBase64(device.public_key), label, passkey })
    } catch (error) {
      // The answer to an earlier try may have been lost on the way
      if (!(error instanceof ConflictError || codeOf(error) === 'conflict') || !(await ownDevice(device.device_id))) throw error
    }
  }

  return {
    ask,
    api,
    subscribe: (listener: () => void) => {
      listeners.add(listener)
      return () => void listeners.delete(listener)
    },
    snapshot: () => snapshot,
    /** Tells which room has something new; null means any of them may have. */
    watch: (watcher: (roomId: string | null) => void) => {
      watchers.add(watcher)
      return () => void watchers.delete(watcher)
    },
    rooms: keeper,
    followLog,
    bindCallMediaPort: bridge.bindCallMediaPort,

    open: () => open(false),
    takeOver: () => open(true),

    enroll: async (label: string, withPasskey: boolean) => {
      draft ??= { device: await ask('draftDevice', { user_id: userId }), proof: null }
      const { device } = draft
      if (withPasskey && !draft.proof) {
        const proof = await tools.passkey({ challenge: device.challenge, salt: device.salt })
        if (!proof.secret) throw new UserFacingError(NO_SECRET)
        draft.proof = proof
      }
      const proof = withPasskey ? draft.proof : null
      await register(label, device, proof)
      const passkey = proof?.secret ? { secret: proof.secret, credential_id: proof.credentialId } : null
      draft = null
      const state = await ask('keepDevice', { passkey }, passkey ? [passkey.secret.buffer] : [])
      // Without this the browser may clear the store when space runs low, and the messages in it with it
      await navigator.storage?.persist?.().catch(() => false)
      await trying(() => begin(state))
    },
    /** Forgets a passkey answer that was not used, so its secret does not stay in the page. */
    dropDraft: () => {
      draft = null
    },

    unlock: async () => {
      if (!locked) return
      const challenge = crypto.getRandomValues(new Uint8Array(32))
      const { secret } = await tools.passkey({ challenge, salt: locked.salt, credentialId: locked.credential_id })
      if (!secret) throw new UserFacingError(NO_SECRET)
      const state = await ask('unlock', { secret }, [secret.buffer])
      await trying(() => begin(state))
    },

    /** For somebody who was told, by a way other than this one, why the server shows another key log. */
    startLogAgain: async () => {
      const state = await ask('startLogAgain', null)
      show({ isForked: false })
      await trying(() => begin(state))
    },

    revoke: async (deviceId: string) => {
      await api.revokeDevice(deviceId)
      if (snapshot.phase.kind === 'ready' && snapshot.phase.deviceId === deviceId) await endHere()
    },
    /** Clears this browser's store, with every message in it. */
    forget: async () => {
      stop()
      const { phase } = snapshot
      const deviceId = phase.kind === 'ready' ? phase.deviceId : locked?.device_id
      // It would go on filling one of the few places a person has for devices
      if (deviceId) await api.revokeDevice(deviceId).catch(() => undefined)
      await ask('forgetDevice', null)
      rooms = null
      locked = null
      show({ phase: { kind: 'none' }, isLive: false, isForked: false, stopped: [] })
    },

    readRoom: async (roomId: string) => {
      const last = await keeper().read(roomId)
      tell(roomId)
      return last
    },
    markRead: async (roomId: string, upTo: number) => {
      await api.markRead(roomId, upTo)
      tell(null)
    },

    /** Follows a room while it is on screen. The result stops that. */
    show: (roomId: string, afterSeq: number) => {
      openRoom = roomId
      live?.follow(roomId, afterSeq)
      return () => {
        if (openRoom === roomId) openRoom = null
        live?.unfollow(roomId)
      }
    },

    getBackupVersion: async () => {
      try {
        return (await api.getBackup()).version
      } catch (error) {
        if (error instanceof NotFoundError) return 0
        throw error
      }
    },

    end: () => {
      stop()
      bridge.end()
      listeners.clear()
      watchers.clear()
    },
  }
}

let current: { epoch: number; session: ChatSession } | null = null

/** The conversations of whoever is signed in now, started when first asked for. */
export function currentChatSession(): ChatSession {
  const { sessionEpoch, accountId, activeGrantId } = getSignedInUserSnapshot()
  if (current?.epoch === sessionEpoch) return current.session
  current?.session.end()
  const session = chatSession(accountId, activeGrantId ?? '', { api: chatApi, bridge: startBridge, live: openLive, passkey: askPasskey })
  current = { epoch: sessionEpoch, session }
  void session.open()
  return session
}

registerSessionTeardown('chat', () => {
  current?.session.end()
  current = null
})

import type { ChatSession } from '@/features/chat'
import { StepUpRequiredError, UserFacingError } from '@/lib/errors'
import { NotFoundError } from '@/lib/storeTypes'
import { consentAnswer } from '../model/consent'
import { soundOnlyRule } from '../model/network'
import { readRoomState } from '../model/roomState'
import { endingOf, isEncrypted, isInside, isSilent, keysRefused, leadsCall, safetyCode, UNTRUSTED } from '../model/words'
import type { startMediaCrypto, MediaCrypto } from '../workerBridge'
import type { CallApi } from './callApi'
import type { LineQuality, Media, MediaPerson, openMedia, Source, Stream } from './media'
import type { Call, PersonState } from './types'

export type CallPhase =
  | { kind: 'outside' }
  | { kind: 'joining' }
  /** The server lets this person in later: when a host does, or once two supervisors are there. */
  | { kind: 'waiting' }
  | { kind: 'inside' }
  | { kind: 'reconnecting' }
  | { kind: 'left' }
  | { kind: 'over'; message: string }
  | { kind: 'failed'; message: string }

export interface CallSnapshot {
  phase: CallPhase
  /** What this person switched on. A pause or a poor line can keep it from being sent for a while. */
  isOn: Readonly<Record<Source, boolean>>
  /** Null while the server allows nothing. */
  allowed: ReadonlySet<Source> | null
  isPaused: boolean
  /** Why this device neither sends nor plays anything, whatever the server says about the call. */
  distrust: string | null
  /** The call fell silent, and this person has switched nothing on since. */
  wasSilenced: boolean
  /** Nothing is sent until the keys have changed. */
  isHeld: boolean
  safetyCode: readonly string[] | null
  /** How many devices hold the keys the code stands for. */
  deviceCount: number
  isSoundOnly: boolean
  isSoundBlocked: boolean
  quality: LineQuality
  people: readonly MediaPerson[]
  streams: readonly Stream[]
  problem: string | null
}

export interface ConnectionTools {
  api: Pick<CallApi, 'get' | 'join' | 'createToken' | 'leave' | 'answerRecording'>
  chat: Pick<ChatSession, 'ask' | 'bindCallMediaPort' | 'watch' | 'readRoom' | 'subscribe' | 'snapshot'> & { rooms: () => Pick<ReturnType<ChatSession['rooms']>, 'refresh' | 'clearOut' | 'shareCallKeys'> }
  crypto: typeof startMediaCrypto
  media: typeof openMedia
  deviceId: string
  /** What the page told this person about the call. Whatever the server says later, nothing leaves with less. */
  isProtected: boolean
  /** The call as just read, or null when it changed and what the page read of it is out of date. */
  onChanged: (call: Call | null) => void
  random?: () => number
}

export type CallConnection = ReturnType<typeof callConnection>

const ELSEWHERE = { kind: 'over', message: 'You joined this call on another device.' } as const
const UNREACHABLE = 'The call could not be reached. Check your connection and try again.'
const SOURCES = ['microphone', 'camera', 'screen'] as const
const NOTHING_ON = { microphone: false, camera: false, screen: false } as const
const OUTSIDE: CallSnapshot = {
  phase: { kind: 'outside' },
  isOn: NOTHING_ON,
  allowed: null,
  isPaused: false,
  distrust: null,
  wasSilenced: false,
  isHeld: false,
  safetyCode: null,
  deviceCount: 0,
  isSoundOnly: false,
  isSoundBlocked: false,
  quality: 'unknown',
  people: [],
  streams: [],
  problem: null,
}

const SHUT_OUT: ReadonlySet<PersonState> = new Set(['left', 'kicked', 'evicted'])
const LOOK_MS = 5000
/** In a call the media server and the conversation say what changed. Looking is for what they miss. */
const LOOKS_SKIPPED_INSIDE = 3
const MEASURE_MS = 1000
/** How long to wait before each new try. A token from just before a change of rights is refused for some seconds. */
const TRY_AGAIN_MS = [500, 1000, 2000, 4000, 8000, 15_000, 15_000, 15_000, 30_000, 30_000]
const KEY_TRIES = 3
const SETTLED_MS = 30_000
/** Hosts change the keys at once. Others give them this long, and then do not all do it together. */
const LEAVE_TO_HOST_MS = 2000
const SPREAD_MS = 3000

const codeOf = (error: unknown) => (error instanceof UserFacingError ? error.code : null)
/** Another try can go better. People may come and go so fast that the conversation has moved on each time its keys were asked for. */
const PASSING = new Set(['server_error', 'calls_unavailable', 'stale'])
/** The server, or this device's own keeper of keys, has said no, and asking again would not change that. */
const isFinal = (error: unknown) => {
  if (error instanceof NotFoundError || error instanceof StepUpRequiredError) return true
  return error instanceof UserFacingError && !error.retryable && error.code !== null && !PASSING.has(error.code)
}

function whyNot(source: Source, error: unknown): string {
  const what = { microphone: 'microphone', camera: 'camera', screen: 'screen' }[source]
  const name = error instanceof Error ? error.name : ''
  if (name === 'NotAllowedError') return source === 'screen' ? 'Your screen is not shared.' : `This browser may not use your ${what}. Allow it in the browser’s settings for this site, then try again.`
  if (name === 'NotFoundError') return `No ${what} was found.`
  if (name === 'NotReadableError') return `Your ${what} is in use by another program.`
  return `Your ${what} could not be switched on. Try again.`
}

const wentOff = (source: Source) => `Your ${source} went off. Check that it is connected and that this browser may use it, then switch it on again.`

/** This device's place in one call: joining, keeping keys and connection up to date, and leaving. */
export function callConnection(callId: string, roomId: string, tools: ConnectionTools) {
  const { api, chat, isProtected, onChanged, random = Math.random } = tools
  let snapshot = OUTSIDE
  const listeners = new Set<() => void>()

  /** Goes up whenever what was going on no longer counts, so that late answers are dropped. */
  let turn = 0
  let isBusy = false
  let call: Call | null = null
  let media: Media | null = null
  let crypto: MediaCrypto | null = null
  let roomVersion = -1
  let requiredEpoch = 0
  let ownSeq = 0
  let isLineSoundOnly = false
  let isTokenSoundOnly = false
  let lineRule = soundOnlyRule()
  let isMeasuring = false
  let connectedAt = 0
  let triesSpent = 0
  const shared = { epoch: -1, seqs: new Set<number>() }
  let sharing: Promise<number> | null = null
  let shareAgain = false
  let raising: Promise<void> | null = null
  let keyProblem: string | null = null
  const stops: (() => void)[] = []
  /** What is being switched now, and on which connection. */
  const settling = new Map<Source, Media>()

  const show = (change: Partial<CallSnapshot>) => {
    snapshot = { ...snapshot, ...change }
    for (const listener of listeners) listener()
  }
  const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))
  const isLate = (mine: number) => mine !== turn

  // Keys

  /** Has the worker of the conversations hand over the keys of everyone who is in the call. The epoch they belong to is the answer. */
  async function shareOnce(): Promise<number> {
    let missing: number[] = []
    const epoch = await chat.rooms().shareCallKeys(roomId, callId, (current) => {
      // Handing keys over is what checks who could use them, so nothing given before counts until that went well
      if (current !== shared.epoch || snapshot.distrust !== null) {
        shared.epoch = current
        shared.seqs = new Set()
      }
      // The safety code belongs to the first connection's keys, whoever is connected
      const wanted = new Set([0, ownSeq, ...(media?.people() ?? []).flatMap((person) => person.rejoinSeq ?? [])])
      missing = [...wanted].filter((seq) => !shared.seqs.has(seq))
      return missing
    })
    // A worker that ended meanwhile took its keys with it
    if (shared.epoch === epoch) for (const seq of missing) shared.seqs.add(seq)
    if (missing.length > 0 && !chat.snapshot().isForked) setDistrust(null)
    return epoch
  }

  function shareKeys(): Promise<number> {
    if (sharing) {
      shareAgain = true
      return sharing
    }
    const work = async () => {
      let epoch: number
      do {
        shareAgain = false
        epoch = await shareOnce()
      } while (shareAgain)
      return epoch
    }
    sharing = work().finally(() => {
      sharing = null
    })
    return sharing
  }

  /** Hands over what is missing, and tries again to change keys that someone was taken out of. */
  const keepKeysCurrent = () => {
    if (!crypto) return
    const mine = turn
    void shareKeys()
      .then(
        (epoch) => {
          if (!isLate(mine)) showKeyProblem(null)
          return epoch
        },
        (error: unknown) => {
          if (!isFinal(error)) throw error
          if (!isLate(mine)) refuseKeys(error as UserFacingError)
          return shared.epoch
        },
      )
      .then((epoch) => (!isLate(mine) && epoch < requiredEpoch ? raiseKeys() : undefined))
      .catch(() => undefined)
  }

  /** The others may go on under keys this device does not take, so its owner has to know why nobody is heard. */
  function refuseKeys({ code, message }: UserFacingError) {
    const untrusted = UNTRUSTED[code ?? '']
    if (untrusted) setDistrust(untrusted)
    else showKeyProblem(keysRefused(code, message, snapshot.distrust === null))
  }

  /** Once two lists of device keys were seen, nobody can say who holds the keys in use. */
  function followKeyLists() {
    if (!isProtected) return
    if (chat.snapshot().isForked) setDistrust(UNTRUSTED.forked_log)
    else if (snapshot.distrust !== null) keepKeysCurrent()
  }

  function showKeyProblem(problem: string | null) {
    if (problem === null && (keyProblem === null || snapshot.problem !== keyProblem)) return
    keyProblem = problem
    show({ problem })
  }

  async function epochNow(): Promise<number> {
    await chat.readRoom(roomId)
    // A device that may not hand over keys can still help to change them
    if (crypto) await shareKeys().catch(() => undefined)
    return (await chat.ask('standing', { room_id: roomId }))?.epoch ?? 0
  }

  /** Someone was taken out, so the keys have to change. One device does that and the others follow. */
  async function raise(): Promise<void> {
    if ((await epochNow()) >= requiredEpoch) return
    if (!leadsCall(call?.me ?? null)) {
      await wait(LEAVE_TO_HOST_MS + random() * SPREAD_MS)
      if (stops.length === 0) return
      if ((await epochNow()) >= requiredEpoch) return
    }
    for (let tries = 0; tries < KEY_TRIES; tries += 1) {
      await chat.rooms().refresh(roomId)
      if ((await epochNow()) >= requiredEpoch) return
    }
    throw new UserFacingError('The keys of this call could not be changed. Try again.', { retryable: true })
  }

  function raiseKeys(): Promise<void> {
    raising ??= raise().finally(() => {
      raising = null
    })
    return raising
  }

  function requireEpoch(epoch: number) {
    if (epoch <= requiredEpoch) return
    requiredEpoch = epoch
    crypto?.require(epoch)
  }

  // What the server says

  function readRoom(text: string | undefined) {
    const state = readRoomState(text)
    if (!state || state.version < roomVersion) return
    roomVersion = state.version
    requireEpoch(state.requiredEpoch)
    setPaused(state.isPaused)
    onChanged(null)
  }

  /** False when the call is no longer what this person joined, which ends it for them. */
  function follow(next: Call): boolean {
    onChanged(next)
    if (isEncrypted(next) !== isProtected) {
      finish({ kind: 'over', message: 'The server changed how this call is protected, so you were taken out of it. Tell KenyaHELP.' })
      return false
    }
    call = next
    if (next.version >= roomVersion) {
      roomVersion = next.version
      requireEpoch(next.required_min_mls_epoch)
      setPaused(next.state === 'safeguarding_paused')
    }
    if (next.me?.is_muted_by_host && snapshot.isOn.microphone) {
      show({ isOn: { ...snapshot.isOn, microphone: false } })
      void settle('microphone')
    }
    return true
  }

  /** Reads the call again and does what it asks for. */
  async function look(): Promise<void> {
    const mine = turn
    const next = await api.get(callId).catch((error: unknown) => {
      if (error instanceof NotFoundError && !isLate(mine)) finish({ kind: 'over', message: 'This call is no longer open to you.' })
      return null
    })
    if (!next || isLate(mine)) return
    if (!follow(next)) return
    const { kind } = snapshot.phase
    if (next.state === 'ended') finish({ kind: 'over', message: endingOf(next) })
    else if (next.me?.state === 'kicked' || next.me?.state === 'evicted') finish({ kind: 'over', message: 'You were taken out of this call.' })
    else if (isElsewhere(next)) finish(ELSEWHERE)
    else if (kind === 'waiting' && next.me && isInside(next.me)) void connect({ kind: 'joining' })
    else if (kind === 'inside') keepKeysCurrent()
  }

  /** Only one device of a person is in a call. Asking for the place back would take it from the other for ever. */
  const isElsewhere = ({ me }: Call) => me !== null && me.device_id !== tools.deviceId && !SHUT_OUT.has(me.state)

  // The connection to the media server

  const isSoundOnly = () => isTokenSoundOnly || isLineSoundOnly

  function showMedia() {
    if (!media) return
    const people = media.people()
    show({ people, streams: media.streams(), isSoundBlocked: !media.canPlaySound(), quality: people.find((person) => person.isLocal)?.quality ?? 'unknown' })
    if (people.some((person) => person.rejoinSeq !== null && !shared.seqs.has(person.rejoinSeq)) && snapshot.distrust === null) keepKeysCurrent()
  }

  /** Whether something may leave this device now: its owner wants it, and neither the server, a silence nor the line says no. */
  const isToSend = (source: Source) => {
    const { isOn, allowed } = snapshot
    if (!isOn[source] || isSilent(snapshot) || !allowed?.has(source)) return false
    // A shared screen is held back instead, because it would have to be chosen again
    return source !== 'camera' || !isSoundOnly()
  }

  /**
   * Brings one source in line with `isToSend`, and looks again after every wait: a person can change their mind while
   * the browser is still asking them. What switches by itself ends up in `followDevice`.
   */
  async function settle(source: Source): Promise<void> {
    const mine = turn
    const used = media
    if (!used || snapshot.phase.kind !== 'inside' || settling.get(source) === used) return
    settling.set(source, used)
    const aim = () => ({ isToBeOn: isToSend(source), isPoor: isSoundOnly() })
    try {
      for (let aimed = aim(), isDone = false; !isDone; ) {
        try {
          await used.setOn(source, aimed.isToBeOn)
        } catch (error) {
          if (isLate(mine)) return
          if (!aimed.isToBeOn) {
            // What cannot be switched off goes with the connection
            lost()
            return
          }
          show({ isOn: { ...snapshot.isOn, [source]: false }, problem: whyNot(source, error) })
        }
        if (isLate(mine)) return
        const next = aim()
        isDone = next.isToBeOn === aimed.isToBeOn && next.isPoor === aimed.isPoor
        if (isDone && !next.isToBeOn && used.isSending(source)) {
          lost()
          return
        }
        aimed = next
      }
    } finally {
      if (settling.get(source) === used) settling.delete(source)
    }
    followDevice(source)
    showMedia()
  }

  /** The media server can open a camera, and an unplugged microphone goes off. The first is undone, and the second said. */
  function followDevice(source: Source) {
    if (!media || snapshot.phase.kind !== 'inside' || settling.get(source) === media) return
    const isWanted = isToSend(source) && !(source === 'screen' && isSoundOnly())
    const isSent = media.isSending(source)
    if (isSent && !isWanted) void settle(source)
    const isGone = source === 'screen' && snapshot.isOn.screen && !media.isOpen(source)
    // Whoever stops sharing in the browser's own bar knows that they did
    if ((!isSent && isWanted) || isGone) show({ isOn: { ...snapshot.isOn, [source]: false }, ...(source === 'screen' ? {} : { problem: wentOff(source) }) })
  }

  /** What is left to say once the server is known to have switched these off. */
  const problemWithout = (sources: readonly Source[]) => (sources.some((source) => snapshot.problem === wentOff(source)) ? null : snapshot.problem)

  /** While the connection is being made again the server's rights are not known, and a choice counts once it stands. */
  function canChoose(source: Source): boolean {
    if (isSilent(snapshot) || (source === 'screen' && isSoundOnly())) return false
    return snapshot.phase.kind === 'inside' ? (snapshot.allowed?.has(source) ?? false) : source !== 'screen'
  }

  const settleAll = () => Promise.all(SOURCES.map(settle))

  /** Whoever was cut off by a silence decides for themself when to be seen and heard again. */
  function changeSilence(change: Partial<Pick<CallSnapshot, 'isPaused' | 'distrust'>>) {
    const isNowSilent = isSilent({ ...snapshot, ...change })
    crypto?.silence(isNowSilent)
    show(isNowSilent ? { ...change, isOn: NOTHING_ON, wasSilenced: true, problem: problemWithout(SOURCES) } : change)
    void settleAll()
  }

  function setPaused(isPaused: boolean) {
    if (isPaused !== snapshot.isPaused) changeSilence({ isPaused })
  }

  function setDistrust(distrust: string | null) {
    if (distrust === snapshot.distrust) return
    // It may say that others still hear this device
    if (distrust !== null) showKeyProblem(null)
    changeSilence({ distrust })
  }

  function followRights() {
    const allowed = media?.allowed() ?? null
    // Whoever is muted by a host decides for themself when to speak again
    const kept = (source: Source) => snapshot.isOn[source] && (allowed?.has(source) ?? false)
    show({
      allowed,
      isOn: { microphone: kept('microphone'), camera: kept('camera'), screen: kept('screen') },
      problem: problemWithout(SOURCES.filter((source) => !allowed?.has(source))),
    })
    void settleAll()
  }

  async function closeMedia(): Promise<void> {
    const old = media
    media = null
    show({ people: [], streams: [], allowed: null })
    await old?.end().catch(() => undefined)
  }

  /** Null only for a call that was never said to be encrypted. The worker can be gone by the time it is needed. */
  function seal(): MediaCrypto | null {
    if (isProtected && !crypto) throw new UserFacingError(UNREACHABLE, { retryable: true })
    return crypto
  }

  async function open(mine: number): Promise<void> {
    const token = await api.createToken(callId, tools.deviceId)
    if (isLate(mine)) return
    isTokenSoundOnly = token.is_audio_only
    ownSeq = token.rejoin_seq
    if (isProtected) {
      crypto ??= tools.crypto(callId, chat.bindCallMediaPort, {
        onStanding: ({ epoch, is_held, sas, device_count }) => {
          show({ isHeld: is_held, safetyCode: sas && safetyCode(sas), deviceCount: device_count })
          if (epoch !== null && epoch < requiredEpoch) void raiseKeys().catch(() => undefined)
        },
        onStopped: () => {
          crypto = null
          shared.epoch = -1
          lost()
        },
      })
      crypto.require(requiredEpoch)
      crypto.silence(isSilent(snapshot))
      await crypto.begin(token.rejoin_seq)
      await shareKeys()
    }
    if (isLate(mine)) return
    const sealing = seal()
    const opened = await tools.media({
      crypto: sealing,
      handlers: {
        onRoomState: (text) => mine === turn && readRoom(text),
        onPeople: () => mine === turn && showMedia(),
        onAllowed: () => mine === turn && followRights(),
        onSwitched: (source) => mine === turn && followDevice(source),
        onLost: () => mine === turn && lost(),
      },
    })
    if (isLate(mine)) return
    media = opened
    await opened.connect(token.url, token.token)
    if (isLate(mine)) {
      await opened.end().catch(() => undefined)
      return
    }
    // With its worker gone the connection would stand and carry nothing
    if (seal() !== sealing) throw new UserFacingError(UNREACHABLE, { retryable: true })
    connectedAt = Date.now()
    show({ phase: { kind: 'inside' }, isSoundOnly: isSoundOnly(), problem: null })
    readRoom(opened.roomState())
    showMedia()
    await opened.setSoundOnly(isSoundOnly())
    if (!isLate(mine)) followRights()
  }

  async function connect(phase: { kind: 'joining' } | { kind: 'reconnecting' }): Promise<void> {
    turn += 1
    const mine = turn
    // A screen has to be chosen again, which only its owner can do
    show({ phase, isOn: { ...snapshot.isOn, screen: false } })
    await closeMedia()
    // A connection that is lost as soon as it opens counts as another try, or this would go round without a rest
    triesSpent = phase.kind === 'reconnecting' && Date.now() - connectedAt < SETTLED_MS ? triesSpent + 1 : 0
    if (triesSpent > 0) await wait(TRY_AGAIN_MS[Math.min(triesSpent, TRY_AGAIN_MS.length) - 1])
    for (let tries = triesSpent; !isLate(mine); tries += 1) {
      try {
        await open(mine)
        return
      } catch (error) {
        if (isLate(mine)) return
        await closeMedia()
        const next = await answerTo(error, tries)
        if (isLate(mine)) return
        if (next) {
          if (next.kind === 'waiting') show({ phase: next })
          else finish(next)
          // The others should not see somebody who never got in
          if (next.kind === 'failed') await api.leave(callId, tools.deviceId).catch(() => undefined)
          return
        }
      }
    }
  }

  /** What a refused connection leads to, or null when it is worth another try. */
  async function answerTo(error: unknown, tries: number): Promise<CallPhase | null> {
    const code = codeOf(error)
    if (code === 'not_admitted') {
      const standing = await api.get(callId).catch(() => null)
      if (standing && isElsewhere(standing)) return ELSEWHERE
      // Somebody who was away for long has lost their place, and asks for it again. Not knowing who holds it is no reason to
      const joined = standing && (await api.join(callId, tools.deviceId).catch((refused: unknown) => (isFinal(refused) ? (refused as UserFacingError) : null)))
      if (joined instanceof Error) return codeOf(joined) === 'call_ended' ? { kind: 'over', message: joined.message } : { kind: 'failed', message: joined.message }
      if (joined && !(joined.me && isInside(joined.me))) return { kind: 'waiting' }
    }
    if (code === 'call_ended') return { kind: 'over', message: 'This call has ended.' }
    if (tries >= TRY_AGAIN_MS.length) return { kind: 'failed', message: error instanceof UserFacingError ? error.message : UNREACHABLE }
    if (code === 'member_removal_commit_required' || code === 'call_rekey_required') {
      const mend = async () => {
        if (code === 'member_removal_commit_required') {
          await chat.rooms().clearOut(roomId)
          return
        }
        if (follow(await api.get(callId))) await raiseKeys()
      }
      if (await mend().then(() => true, () => false)) return null
    } else if (code !== 'not_admitted' && isFinal(error)) return { kind: 'failed', message: (error as UserFacingError).message }
    await wait(TRY_AGAIN_MS[tries] * (0.75 + random() / 2))
    return null
  }

  function lost() {
    // Before that, the attempt that is under way fails by itself and is made again
    if (snapshot.phase.kind !== 'inside') return
    void connect({ kind: 'reconnecting' })
    void look()
  }

  async function measure(): Promise<void> {
    if (!media || isMeasuring || snapshot.phase.kind !== 'inside') return
    isMeasuring = true
    const measured = media
    try {
      const isPoor = lineRule(await measured.measureLoss(), Date.now())
      if (isPoor === isLineSoundOnly || measured !== media) return
      isLineSoundOnly = isPoor
      show({ isSoundOnly: isSoundOnly() })
      await measured.setSoundOnly(isSoundOnly()).catch(() => undefined)
      if (measured === media) await settleAll()
    } catch {
      // A connection that is closing has nothing to report
    } finally {
      isMeasuring = false
    }
  }

  function begin() {
    let ticks = 0
    const looking = setInterval(() => {
      ticks += 1
      if (snapshot.phase.kind !== 'inside' || ticks % LOOKS_SKIPPED_INSIDE === 0) void look()
    }, LOOK_MS)
    const measuring = setInterval(() => void measure(), MEASURE_MS)
    stops.push(
      chat.watch((changed) => {
        if (changed === null || changed === roomId) void look()
      }),
      chat.subscribe(followKeyLists),
      () => clearInterval(looking),
      () => clearInterval(measuring),
    )
    followKeyLists()
  }

  function finish(phase: CallPhase) {
    turn += 1
    for (const stop of stops.splice(0)) stop()
    void closeMedia()
    crypto?.end()
    crypto = null
    shared.epoch = -1
    show({ ...OUTSIDE, phase })
    onChanged(null)
  }

  return {
    subscribe: (listener: () => void) => {
      listeners.add(listener)
      return () => void listeners.delete(listener)
    },
    snapshot: () => snapshot,

    /** `hasAgreed` says that the person just agreed to be recorded. */
    join: async (wanted: { microphone: boolean; camera: boolean }, hasAgreed: boolean): Promise<void> => {
      if (isBusy) return
      isBusy = true
      turn += 1
      const mine = turn
      lineRule = soundOnlyRule()
      isLineSoundOnly = false
      show({ ...OUTSIDE, phase: { kind: 'joining' }, isOn: { ...wanted, screen: false } })
      try {
        // The server lets in only a device that holds a place in the conversation's encryption
        await chat.readRoom(roomId)
        const joined = await api.join(callId, tools.deviceId)
        if (isLate(mine)) return
        if (!follow(joined)) return
        if (hasAgreed && !follow(await api.answerRecording(callId, await consentAnswer('GRANTED')))) return
        if (isLate(mine)) return
        begin()
        if (joined.me && isInside(joined.me)) await connect({ kind: 'joining' })
        else show({ phase: { kind: 'waiting' } })
      } catch (error) {
        if (isLate(mine)) return
        finish({ kind: 'failed', message: error instanceof UserFacingError && error.message ? error.message : 'The call could not be joined. Try again.' })
      } finally {
        isBusy = false
      }
    },

    switch: async (source: Source, isOn: boolean): Promise<void> => {
      if (isOn && !canChoose(source)) return
      show({ isOn: { ...snapshot.isOn, [source]: isOn }, problem: null, wasSilenced: snapshot.wasSilenced && !isOn })
      await settle(source)
    },
    playSound: async () => {
      await media?.playSound()
      showMedia()
    },
    look,

    leave: async (): Promise<void> => {
      if (stops.length === 0 && snapshot.phase.kind !== 'joining') return
      finish({ kind: 'left' })
      await api.leave(callId, tools.deviceId).catch(() => undefined)
    },
  }
}

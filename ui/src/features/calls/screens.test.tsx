import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Room } from '@/features/chat'
import { signedInUser, signInSession, signOutSession, type SignedInUserSnapshot } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import type { CallSnapshot } from './api/callConnection'
import { callKeys } from './api/keys'
import type { MediaPerson, Source, Stream } from './api/media'
import type { Call, CallPerson, CallSummary, Recording } from './api/types'
import { PeoplePanel } from './components/PeoplePanel'
import { CallPage, RoomCalls } from './index'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

vi.mock('@/features/chat/api/chatSession', () => ({
  currentChatSession: () => ({
    subscribe: () => () => undefined,
    snapshot: () => READY,
    watch: () => () => undefined,
  }),
}))
const READY = vi.hoisted(() => ({ phase: { kind: 'ready', deviceId: 'device-0', withPasskey: true }, isLive: true, isForked: false }))

const page = vi.hoisted(() => ({ snapshot: {} as unknown, canJoin: true, room: undefined as unknown }))
vi.mock('@/features/chat', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/features/chat')>()), useRoom: () => ({ data: page.room }) }))
vi.mock('./hooks/useCallConnection', () => ({ useCallConnection: () => ({ ...(page.snapshot as object), canJoin: page.canJoin, connection: {} }) }))

const AT = '2026-12-26T09:00:00Z'
const person = (change: Partial<CallPerson> = {}): CallPerson => ({
  id: 'p-0', user_id: 'user-0', name: 'Amani Test', device_id: 'device-0', leaf_index: 0, role: 'participant', state: 'connected', hand_raised: false, is_muted_by_host: false, is_on_stage: false, joined_at: AT, ...change,
})
const juma = (change: Partial<CallPerson> = {}) => person({ id: 'p-1', user_id: 'user-1', name: 'Juma Test', device_id: 'device-1', leaf_index: 1, ...change })
const aSummary = (change: Partial<CallSummary> = {}): CallSummary => ({
  id: 'call', room_id: 'room', kind: 'committee_meeting', state: 'live', topic: '', created_by: 'user-1', scheduled_for: null, started_at: null, is_recorded: false, ...change,
})
const aCall = (change: Partial<Call> = {}): Call => ({
  ...aSummary(), version: 1, encryption_mode: 'sframe_e2ee', is_locked: false, waiting_room_enabled: false, camera_allowed: true, screen_share_allowed: true, stage_mode: false, required_min_mls_epoch: 0, paused_until: null, ended_at: null, ended_reason: null, me: person(), people: [person(), juma()], recording: null, ...change,
})
const aRecording = (change: Partial<Recording> = {}): Recording => ({ status: 'off', officers_agreed: 0, officers_needed: 2, own_answer: null, waiting_for: 2, ...change })
const boardMeeting = (recording: Partial<Recording> = {}, change: Partial<Call> = {}) =>
  aCall({ kind: 'board_governance', encryption_mode: 'board_governance_recorded', is_recorded: true, recording: aRecording(recording), ...change })

const ALL: ReadonlySet<Source> = new Set(['microphone', 'camera', 'screen'])
const OFF = { microphone: false, camera: false, screen: false }
const snapshot = (change: Partial<CallSnapshot> = {}): CallSnapshot => ({
  phase: { kind: 'outside' }, isOn: OFF, allowed: ALL, isPaused: false, distrust: null, wasSilenced: false, isHeld: false, safetyCode: null, deviceCount: 0, isSoundOnly: false, isSoundBlocked: false, quality: 'good', people: [], streams: [], problem: null, ...change,
})
const inside = (change: Partial<CallSnapshot> = {}) => snapshot({ phase: { kind: 'inside' }, ...change })
const present = (identity: string, change: Partial<MediaPerson> = {}): MediaPerson => ({ identity, isLocal: false, rejoinSeq: 0, isSpeaking: false, isMuted: false, quality: 'good', ...change })
const aStream = (identity: string, source: Stream['source'], isLocal = false): Stream => ({ id: `${identity}-${source}`, identity, source, isLocal, attach: () => () => undefined })
const aRoom = (change: Partial<Room> = {}) => ({ id: 'room', kind: 'committee', ...change }) as Room

const signIn = (role: string, scope: SignedInUserSnapshot['scope'] = [{ kind: 'ORGANIZATION' }]) =>
  signInSession({ memberId: 'm-0', accountId: 'user-0', name: 'Amani Test', initials: 'AT', role, scope, activeGrantId: 'g-0' })

function render(link: string, fill: (client: QueryClient, keys: ReturnType<typeof callKeys>) => void, panel: React.ReactNode = null) {
  const client = new QueryClient()
  fill(client, callKeys(signedInUser))
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[link]}>
        <Routes>
          <Route path="/calls/:callId" element={<CallPage />} />
          <Route path="*" element={panel} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

/** The call's page as it stands with this call and this connection. */
const shown = (call: Call, state: CallSnapshot = snapshot()) => {
  page.snapshot = state
  return render('/calls/call', (client, keys) => client.setQueryData(keys.call('call'), call))
}
const people = (call: Call, there: readonly MediaPerson[] = []) => render('/', () => undefined, <PeoplePanel call={call} present={there} />)
const above = (items: CallSummary[], takes_calls = true) => render('/', (client, keys) => client.setQueryData(keys.room('room'), { items, takes_calls }), <RoomCalls room={aRoom()} />)

/** The opening tag of the button that says this. */
const button = (markup: string, words: string) => {
  const end = markup.indexOf(words)
  return end < 0 ? '' : markup.slice(markup.lastIndexOf('<button', end), end)
}
/** Where the element that `markup` starts in ends. */
const closingOf = (markup: string) => {
  let depth = 1
  for (const { 0: tag, index } of markup.matchAll(/<\/?div\b/g)) {
    depth += tag === '<div' ? 1 : -1
    if (depth === 0) return index
  }
  return markup.length
}
const isOff = (markup: string, words: string) => / disabled=""/.test(button(markup, words))

beforeEach(() => {
  stubMemoryStorage()
  signIn('Committee member')
  page.canJoin = true
  page.room = undefined
})
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('before joining', () => {
  it('says how the call is protected, and starts with the camera off', () => {
    const markup = shown(aCall({ topic: 'School fees' }))
    expect(markup).toContain('School fees')
    expect(markup).toContain('>End-to-end encrypted')
    expect(markup).toContain('Your camera is off')
    expect(isOff(markup, 'Join the call')).toBe(false)
  })

  it('leads back with a full page load, which gives up the right to the camera', () => {
    expect(shown(aCall())).toMatch(/<a href="[^"]*chat\/room"/)
  })

  it('never offers to join without encryption when the browser cannot encrypt', () => {
    page.canJoin = false
    const markup = shown(aCall())
    expect(markup).toContain('This browser cannot join encrypted calls')
    expect(markup).not.toContain('Join the call')
  })

  it('asks for agreement before a recorded meeting, and not again from somebody who agreed', () => {
    const asked = shown(boardMeeting())
    expect(asked).toContain('Not end-to-end encrypted')
    expect(asked).toContain('I agree to be recorded.')
    expect(isOff(asked, 'Agree and join')).toBe(true)
    const agreed = shown(boardMeeting({ own_answer: 'GRANTED' }))
    expect(agreed).toContain('Before you join')
    expect(agreed).not.toContain('I agree to be recorded.')
    expect(isOff(agreed, 'Join the call')).toBe(false)
  })

  it('says that two adults watch over a call with somebody under 18', () => {
    expect(shown(aCall({ kind: 'safeguarded_minor' }))).toContain('Two vetted adults watch over this call')
  })

  it('lets only whoever planned a call start it or call it off', () => {
    const planned = (created_by: string) => shown(aCall({ state: 'scheduled', scheduled_for: AT, created_by }))
    expect(planned('user-0')).toContain('Start the call')
    expect(planned('user-0')).toContain('Cancel this call')
    expect(planned('user-1')).not.toContain('Start the call')
  })
})

describe('while waiting and afterwards', () => {
  it('tells the waiting room from waiting for two vetted adults', () => {
    const waiting = snapshot({ phase: { kind: 'waiting' } })
    expect(shown(aCall({ me: person({ state: 'waiting_room' }) }), waiting)).toContain('You are in the waiting room')
    expect(shown(aCall({ me: person({ state: 'waiting_for_supervisors' }) }), waiting)).toContain('Waiting for two vetted adults')
  })

  it.each([
    [{ kind: 'over', message: 'You were taken out of this call.' }, 'You were taken out of this call.', 'Join again'],
    [{ kind: 'failed', message: 'The call is locked.' }, 'The call is locked.', 'Join the call'],
  ] as const)('says why this person is not in it: %o', (phase, words, missing) => {
    const markup = shown(aCall(), snapshot({ phase }))
    expect(markup).toContain(words)
    expect(markup).not.toContain(missing)
  })

  it('says why a call that is over ended', () => {
    expect(shown(aCall({ state: 'ended', ended_reason: 'chaperone_minimum_lost' }))).toContain('two vetted adults were no longer watching')
  })
})

describe('a call with a donor', () => {
  const NOTICE = 'Do not name a graduate'
  const beside = (state: CallSnapshot, isOpenToDonors = true) => {
    page.room = aRoom({ kind: 'stakeholder', is_open_to_donors: isOpenToDonors })
    return shown(aCall(), state)
  }

  it('reminds staff before they join and throughout the call, with the messages folded away', () => {
    for (const state of [snapshot(), inside()]) {
      const markup = beside(state)
      expect(markup).toContain(NOTICE)
      expect(markup).toContain('join its calls')
      expect(beside(state, false)).not.toContain(NOTICE)
    }
  })

  it('says nothing of it to the donor', () => {
    signIn('Donor partner', [])
    for (const state of [snapshot(), inside()]) expect(beside(state)).not.toContain(NOTICE)
  })
})

describe('in the call', () => {
  it('shows the safety code and who is there', () => {
    const markup = shown(aCall(), inside({ safetyCode: ['01234', '56789'], people: [present('user-0:device-0', { isLocal: true }), present('user-1:device-1', { isMuted: true })], streams: [aStream('user-1:device-1', 'camera'), aStream('user-1:device-1', 'microphone')] }))
    expect(markup).toContain('01234 56789')
    expect(markup).toContain('Camera of Juma Test')
    expect(markup).toContain('Microphone off')
    expect(markup.match(/<audio/g)).toHaveLength(1)
  })

  it('never plays back this person’s own sound', () => {
    expect(shown(aCall(), inside({ streams: [aStream('user-0:device-0', 'microphone', true)] }))).not.toContain('<audio')
  })

  it('shows no picture and plays no sound while the call is paused', () => {
    const markup = shown(aCall({ state: 'safeguarding_paused' }), inside({ isPaused: true, people: [present('user-1:device-1')], streams: [aStream('user-1:device-1', 'camera'), aStream('user-1:device-1', 'microphone')] }))
    expect(markup).toContain('This call is paused')
    expect(markup).not.toMatch(/<video|<audio/)
    expect(shown(aCall(), inside({ streams: [aStream('user-1:device-1', 'microphone')] }))).toContain('<audio')
  })

  it('says after a pause that microphone and camera are off, until one is switched on', () => {
    const words = 'Your microphone and camera have been switched off'
    expect(shown(aCall(), inside({ wasSilenced: true }))).toContain(words)
    expect(shown(aCall({ state: 'safeguarding_paused' }), inside({ isPaused: true, wasSilenced: true }))).not.toContain(words)
    expect(shown(aCall(), inside())).not.toContain(words)
  })

  it('warns for as long as a screen is shared', () => {
    expect(shown(aCall(), inside())).not.toContain('Everyone in the call sees your screen')
    const markup = shown(aCall(), inside({ isOn: { ...OFF, screen: true }, streams: [aStream('user-0:device-0', 'screen', true)] }))
    expect(markup).toContain('Everyone in the call sees your screen')
    expect(markup).toContain('Stop sharing')
  })

  it('does not say that a screen is seen while it is being chosen or held back', () => {
    const chosen = { ...OFF, screen: true }
    expect(shown(aCall(), inside({ isOn: chosen }))).not.toContain('Everyone in the call sees your screen')
    const held = shown(aCall(), inside({ isOn: chosen, isSoundOnly: true }))
    expect(held).not.toContain('Everyone in the call sees your screen')
    expect(held).toContain('Nobody sees your screen now')
    expect(held).toContain('Stop sharing')
  })

  it.each([
    ['a lost connection', { phase: { kind: 'reconnecting' } }, 'Your connection was lost'],
    ['a pause', { isPaused: true }, 'This call is paused'],
    ['the end of a pause', { wasSilenced: true }, 'The call goes on'],
    ['new keys', { isHeld: true }, 'Nothing you say or show'],
    ['a poor line', { isSoundOnly: true }, 'Only sound is sent'],
  ] as const)('announces %s in a region that was there before', (_, change, words) => {
    const regions = (markup: string) => markup.match(/role="status"/g)
    expect(regions(shown(aCall(), inside()))).toHaveLength(1)
    const markup = shown(aCall(), inside(change))
    expect(regions(markup)).toHaveLength(1)
    expect(markup.slice(markup.indexOf('role="status"'))).toContain(words)
  })

  it.each<[string, Partial<Call>, Partial<CallSnapshot>, string]>([
    ['that a host muted this person', { me: person({ is_muted_by_host: true }) }, { allowed: new Set<Source>() }, 'A host muted you'],
    ['that a shared screen is held back', {}, { isOn: { ...OFF, screen: true }, isSoundOnly: true }, 'Nobody sees your screen now'],
  ])('announces %s in that region too', (_, call, change, words) => {
    const markup = shown(aCall(call), inside(change))
    const region = markup.slice(markup.indexOf('role="status"'), markup.indexOf('role="toolbar"'))
    expect(region.slice(0, closingOf(region))).toContain(words)
  })

  it('shows and plays nothing while nobody can say who listens, and says why', () => {
    const streams = [aStream('user-1:device-1', 'camera'), aStream('user-1:device-1', 'microphone')]
    const markup = shown(aCall(), inside({ distrust: 'Two lists were seen.', wasSilenced: true, people: [present('user-1:device-1')], streams }))
    expect(markup).toMatch(/role="alert"[^>]*>Two lists were seen\./)
    expect(markup).not.toMatch(/<video|<audio/)
    expect(markup).not.toContain('The call goes on')
    expect(isOff(markup, 'Microphone</span>')).toBe(true)
  })

  it('says that nothing is sent while the keys change', () => {
    expect(shown(aCall(), inside({ isHeld: true }))).toContain('Nothing you say or show is being sent')
  })

  it('closes what the server does not allow, and says why', () => {
    const noCamera = shown(aCall({ camera_allowed: false }), inside({ allowed: new Set<Source>(['microphone', 'screen']) }))
    expect(noCamera).toContain('The host has switched cameras off')
    expect(isOff(noCamera, 'Camera</span>')).toBe(true)
    expect(isOff(noCamera, 'Microphone</span>')).toBe(false)
    expect(shown(aCall({ me: person({ is_muted_by_host: true }) }), inside({ allowed: new Set() }))).toContain('A host muted you')
    expect(shown(aCall({ stage_mode: true }), inside({ allowed: new Set() }))).toContain('Only people on stage can speak')
  })

  it('offers sound to a browser that keeps it off', () => {
    expect(shown(aCall(), inside({ isSoundBlocked: true }))).toContain('Turn on sound')
  })

  it('lets only hosts end the call for everyone', () => {
    expect(shown(aCall(), inside())).not.toContain('End for everyone')
    expect(shown(aCall({ me: person({ role: 'co_host' }) }), inside())).toContain('End for everyone')
  })

  it('counts who waits and who raised a hand for a host only', () => {
    const busy = [person(), juma({ state: 'waiting_room' }), juma({ id: 'p-2', user_id: 'user-2', device_id: 'device-2', hand_raised: true })]
    expect(shown(aCall({ me: person({ role: 'host' }), people: busy }), inside())).toContain('(2 new)')
    expect(shown(aCall({ people: busy }), inside())).not.toContain('new)')
  })
})

describe('the recording of a board meeting', () => {
  it('says how it stands to everyone, and that the server can listen', () => {
    const markup = shown(boardMeeting({ status: 'running', officers_agreed: 2, own_answer: 'GRANTED' }), inside())
    expect(markup).toContain('This meeting is being recorded.')
    expect(markup).toContain('call server can hear and see it')
    expect(markup).toContain('Take back my agreement')
  })

  it('asks only those who can be officers of the board to agree to it, and only until enough have', () => {
    expect(shown(boardMeeting(), inside())).toContain('Agree as an officer')
    expect(shown(boardMeeting({ officers_agreed: 2 }), inside())).not.toContain('Agree as an officer')
    signIn('Leadership coordinator')
    expect(shown(boardMeeting(), inside())).not.toContain('Agree as an officer')
  })

  it('is absent from an encrypted call', () => {
    expect(shown(aCall(), inside())).not.toContain('aria-label="Recording"')
  })
})

describe('people and rules', () => {
  const host = person({ role: 'host' })

  it('gives somebody without a lead nothing to change', () => {
    const markup = people(aCall({ people: [person(), juma(), juma({ id: 'p-2', state: 'waiting_room', name: 'Neema Test' })] }))
    expect(markup).toContain('Neema Test')
    for (const words of ['Let in', 'Mute everyone except hosts', 'Remove', 'Rules of this call']) expect(markup).not.toContain(words)
  })

  it('lets a host admit, mute, promote and remove', () => {
    const markup = people(aCall({ me: host, people: [host, juma(), juma({ id: 'p-2', state: 'waiting_room', name: 'Neema Test' })] }))
    for (const words of ['Let in Neema Test', 'Mute everyone except hosts', 'Actions for Juma Test', 'Make co-host', 'Lock the call']) expect(markup).toContain(words)
    expect(markup).not.toContain('Actions for Amani Test')
  })

  it('keeps a co-host from acting on the host', () => {
    const coHost = person({ role: 'co_host' })
    expect(people(aCall({ me: coHost, people: [coHost, juma({ role: 'host' })] }))).not.toContain('Actions for Juma Test')
  })

  it('offers no way in to somebody who waits for two vetted adults', () => {
    const markup = people(aCall({ me: host, people: [host, juma({ state: 'waiting_for_supervisors' })] }))
    expect(markup).toContain('Until two vetted adults are there')
    expect(markup).not.toContain('Let in')
  })

  it('puts raised hands first and shows who is silent', () => {
    const markup = people(aCall({ people: [person(), juma({ hand_raised: true })] }), [present('user-0:device-0', { isLocal: true, isMuted: true })])
    expect(markup.indexOf('Juma Test')).toBeLessThan(markup.indexOf('Amani Test'))
    expect(markup).toContain('Microphone off')
  })
})

describe('the calls of a conversation', () => {
  it('leads to an open call with a full page load, and offers no second one', () => {
    const markup = above([aSummary({ topic: 'School fees' })])
    expect(markup).toMatch(/<a href="[^"]*calls\/call"/)
    expect(markup).toContain('School fees')
    expect(markup).not.toContain('Start a call')
  })

  it('lists what is planned beside the way to start one now', () => {
    const markup = above([aSummary({ state: 'scheduled', scheduled_for: AT })])
    expect(markup).toContain('Planned calls')
    expect(markup).toContain('Start a call')
  })

  it('offers no call in a conversation that takes none', () => {
    expect(above([], false)).toBe('')
    const markup = above([aSummary({ state: 'scheduled', scheduled_for: AT })], false)
    expect(markup).toContain('Planned calls')
    expect(markup).not.toMatch(/Start a call|Plan a call/)
  })

  it('shows nothing to somebody who may not start one when there is none', () => {
    signIn('Graduate', [])
    expect(above([])).toBe('')
    expect(above([aSummary()])).toContain('Join')
  })
})

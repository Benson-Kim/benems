import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { signedInUser, signInSession, signOutSession, type SignedInUserSnapshot } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import type { ChatSnapshot } from './api/chatSession'
import { chatKeys } from './api/keys'
import type { ChannelPolicy, Device, Participant, Room } from './api/types'
import { ChosenPeople } from './components/ChosenPeople'
import { RoomChat } from './components/RoomView'
import { ChatDevicesPage, ChatPage, ChatReportsPage } from './index'
import type { PersonKeys, RoomNote, ShownMessage } from './model/workerProtocol'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

const chat = vi.hoisted(() => ({ snapshot: {} as unknown }))
vi.mock('./api/chatSession', () => ({
  currentChatSession: () => ({ subscribe: () => () => undefined, snapshot: () => chat.snapshot, watch: () => () => undefined }),
}))

type Keys = ReturnType<typeof chatKeys>
type Fill = (client: QueryClient, keys: Keys) => void

const READY: ChatSnapshot = { phase: { kind: 'ready', deviceId: 'd-1', withPasskey: true }, isLive: true, isForked: false }
const AT = '2026-12-26T09:00:00Z'
const someone = (user_id: string, name: string): Participant => ({ user_id, name, capacity: 'member', is_manager: false, joined_at: AT })
const aRoom = (change: Partial<Room> = {}): Room => ({
  id: 'r-1', kind: 'committee', title: '', beneficiary_id: null, is_safeguarding: false, is_open_to_donors: false, current_epoch: 3, last_seq: 4, last_read_seq: 4, is_manager: true, needs_removal: false, is_paused: false, last_activity_at: AT, people: [someone('a-1', 'Amani Test'), someone('a-2', 'Juma Test')], group_id: '', devices: [], leaves: [], removals: [], ...change,
})
const aMessage = (change: Partial<ShownMessage> = {}): ShownMessage => ({
  id: 'm-1', room_id: 'r-1', seq: 4, sent_at: AT, sender_user_id: 'a-2', sender_device_id: 'd-2', text: 'See you at nine', files: [], refused: null, ...change,
})
const theirKeys = (change: Partial<PersonKeys> = {}): PersonKeys => ({ user_id: 'a-2', standing: 'same', verified: false, must_accept: false, ...change })
const aNote = (change: Partial<RoomNote>): RoomNote => ({ seq: 3, at: AT, joined: [], left: [], added_device: [], removed_device: [], restored: false, ...change })
const pageOf = <T,>(...items: T[]) => ({ pages: [{ items, next_cursor: null }], pageParams: [null] })
const signIn = (role: string, change: Partial<SignedInUserSnapshot> = {}) =>
  signInSession({ memberId: 'm-1', accountId: 'a-1', name: 'Amani Test', initials: 'AT', role, scope: [{ kind: 'ORGANIZATION' }], activeGrantId: 'g-1', ...change })

function render(link: string, fill: Fill = () => undefined, beside = aRoom()) {
  const client = new QueryClient()
  fill(client, chatKeys(signedInUser))
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[link]}>
        <Routes>
          <Route path="/chat/:roomId?" element={<ChatPage aboveMessages={() => 'Something beside it'} />} />
          <Route path="/beside" element={<RoomChat room={beside} />} />
          <Route path="/chat/devices" element={<ChatDevicesPage />} />
          <Route path="/chat/reports" element={<ChatReportsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const inRoom = (room: Room, messages: ShownMessage[] = [], keys = theirKeys(), notes: RoomNote[] = []): Fill => (client, at) => {
  client.setQueryData(at.rooms, pageOf(room))
  client.setQueryData(at.room('r-1'), room)
  client.setQueryData(at.messages('r-1'), { pages: [{ messages, notes, before_seq: null, last_seq: messages.at(-1)?.seq ?? 0 }], pageParams: [null] })
  client.setQueryData(at.trust(['a-2']), [keys])
}

beforeEach(() => {
  stubMemoryStorage()
  signIn('Committee member')
  chat.snapshot = READY
})
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('before this browser can open conversations', () => {
  const standing = (phase: ChatSnapshot['phase']) => {
    chat.snapshot = { phase, isLive: false, isForked: false }
    return render('/chat')
  }

  it('offers to add it, and lets someone without a sensitive role leave the passkey out', () => {
    expect(standing({ kind: 'none' })).toContain('Protect them with my passkey')
  })

  it('asks for a passkey without a choice when the role or a safeguarding appointment needs one', () => {
    signIn('Committee member', { hasSafeguardingGrant: true })
    const page = standing({ kind: 'none' })
    expect(page).toContain('Your role needs a passkey')
    expect(page).not.toContain('Protect them with my passkey')
  })

  it.each([
    [{ kind: 'locked' }, 'Your conversations are locked'],
    [{ kind: 'elsewhere' }, 'open in another tab'],
    [{ kind: 'removed' }, 'was removed from your conversations'],
    [{ kind: 'failed', message: 'No connection.' }, 'No connection.'],
  ] as const)('says what stands in the way: %o', (phase, words) => {
    const page = standing(phase)
    expect(page).toContain(words)
    expect(page).not.toContain('New conversation')
  })
})

describe('the conversations page', () => {
  it('names a room after the others in it and marks what is new', () => {
    const page = render('/chat', (client, keys) => client.setQueryData(keys.rooms, pageOf(aRoom({ last_seq: 9 }))))
    expect(page).toContain('href="/chat/r-1"')
    expect(page).toContain('Juma Test')
    expect(page).not.toContain('Amani Test')
    expect(page).toContain('>New<')
  })

  it('lets only staff start a conversation', () => {
    expect(render('/chat')).toContain('New conversation')
    signIn('Graduate', { scope: [] })
    expect(render('/chat')).not.toContain('New conversation')
  })
})

describe('starting a conversation', () => {
  it.each([true, false])('shows whom somebody picked, with a way to leave them out (watched over: %s)', (isWatched) => {
    const page = renderToStaticMarkup(
      <ChosenPeople people={[{ user_id: 'a-2', name: 'Juma Test', capacity: 'member' }]} isWatched={isWatched} onSupervisor={() => undefined} onLeaveOut={() => undefined} />,
    )
    expect(page).toContain('Leave out \u2068Juma Test\u2069')
    expect(page.includes('Vetted supervisor')).toBe(isWatched)
  })
})

describe('a room', () => {
  it('says before anything is sent who cannot read it, and is quiet once they can', () => {
    const joined = { devices: [{ id: 'd-2', user_id: 'a-2', public_key: '', approved_by_passkey: true, confirmed_by_device_id: null, is_revoked: false }], leaves: [{ leaf_index: 1, device_id: 'd-2' }] }
    expect(render('/chat/r-1', inRoom(aRoom()))).toContain('cannot read what you write now')
    expect(render('/chat/r-1', inRoom(aRoom(joined)))).not.toContain('cannot read what you write now')
  })

  it.each(['stakeholder', 'direct'] as const)('tells staff that a donor reads along, before the first message and after it (%s)', (kind) => {
    const words = ['can read it', 'Nobody reviews', 'Do not name a graduate', 'share nothing that has not been published']
    const room = aRoom({ kind, is_open_to_donors: true })
    for (const page of [render('/chat/r-1', inRoom(room)), render('/chat/r-1', inRoom(room, [aMessage()]))]) for (const word of words) expect(page).toContain(word)
    expect(render('/chat/r-1', inRoom(aRoom()))).not.toContain('This conversation is for a donor')
    signIn('Donor partner', { scope: [] })
    expect(render('/chat/r-1', inRoom(room))).not.toContain('This conversation is for a donor')
  })

  it('shows messages as words, never as markup', () => {
    const page = render('/chat/r-1', inRoom(aRoom(), [aMessage({ text: '<img src=x onerror=alert(1)>' })]))
    expect(page).toContain('&lt;img src=x')
    expect(page).toContain('Report this message')
  })

  it('shows a refused message by its reason only, with nothing to report', () => {
    const page = render('/chat/r-1', inRoom(aRoom(), [aMessage({ text: '', refused: 'This message was changed on the way.' })]))
    expect(page).toContain('This message was changed on the way.')
    expect(page).not.toContain('Report this message')
  })

  it('warns of a changed key, and stays quiet otherwise', () => {
    expect(render('/chat/r-1', inRoom(aRoom()))).not.toContain('has a new device')
    expect(render('/chat/r-1', inRoom(aRoom(), [], theirKeys({ standing: 'changed' })))).toContain('Juma Test</bdi> has a new device')
  })

  it('keeps the words but sends nothing while somebody has keys that must be accepted', () => {
    const sendButton = (page: string) => page.match(/<button[^>]*type="submit"[^>]*>/)?.[0]
    const words = 'before you can write'
    expect(render('/chat/r-1', inRoom(aRoom(), [], theirKeys({ standing: 'changed' })))).not.toContain(words)
    const page = render('/chat/r-1', inRoom(aRoom(), [], theirKeys({ standing: 'changed', must_accept: true })))
    expect(page).toContain(words)
    expect(page).toContain('<textarea')
    expect(sendButton(page)).toContain('disabled')
  })

  it('keeps to the same beside a call', () => {
    const page = render('/beside', inRoom(aRoom(), [], theirKeys({ standing: 'changed', must_accept: true })))
    expect(page).toContain('Compare the new numbers or accept the new device above')
    expect(page).toContain('Juma Test')
    expect(render('/beside', inRoom(aRoom()))).not.toContain('accept the new device')
  })

  it('says beside a call why nobody can write', () => {
    expect(render('/beside', inRoom(aRoom()))).not.toContain('two vetted adults')
    expect(render('/beside', inRoom(aRoom()), aRoom({ is_paused: true }))).toContain('Nobody can write here until two vetted adults')
  })

  it('offers nothing else in the room while the key log is split', () => {
    expect(render('/chat/r-1', inRoom(aRoom()))).toContain('Something beside it')
    chat.snapshot = { ...READY, isForked: true }
    expect(render('/chat/r-1', inRoom(aRoom()))).not.toContain('Something beside it')
  })

  it('marks between the messages who came, who left and where the server was put back', () => {
    const notes = [aNote({ joined: ['a-2'], added_device: ['a-1'] }), aNote({ seq: 4.000001, left: ['a-9'] }), aNote({ seq: 5, restored: true })]
    const page = render('/chat/r-1', inRoom(aRoom(), [aMessage()], theirKeys(), notes))
    const places = ['Juma Test</bdi> can read this conversation from here on', 'You use one more device', 'See you at nine', 'Someone who left</bdi> can no longer read', 'put back to an earlier copy'].map((words) => page.indexOf(words))
    expect(places).not.toContain(-1)
    expect(places).toEqual([...places].sort((a, b) => a - b))
  })

  it('says what accepting without comparing takes away, and only where numbers were compared', () => {
    const page = (must_accept: boolean) => render('/chat/r-1', inRoom(aRoom(), [], theirKeys({ standing: 'changed', must_accept })))
    expect(page(true)).toContain('no longer count as compared')
    expect(page(false)).not.toContain('no longer count as compared')
  })

  it('takes away the place to write when the room is paused or the key log is split', () => {
    expect(render('/chat/r-1', inRoom(aRoom()))).toContain('<textarea')
    expect(render('/chat/r-1', inRoom(aRoom({ is_paused: true })))).not.toContain('<textarea')
    chat.snapshot = { ...READY, isForked: true }
    const page = render('/chat/r-1', inRoom(aRoom()))
    expect(page).not.toContain('<textarea')
    expect(page).toContain('two different lists of device keys')
    expect(page).toContain('Read the list again')
  })
})

describe('the devices page', () => {
  it('warns of a browser nobody vouched for, and leaves out those already removed', () => {
    const aDevice = (change: Partial<Device>): Device => ({
      id: 'd-1', label: 'Laptop', public_key: '', enrolled_at: AT, approved_by_passkey: true, confirmed_by_device_id: null, one_time_keys_left: 5, last_resort_used_at: null, revoked_at: null, ...change,
    })
    const page = render('/chat/devices', (client, keys) =>
      client.setQueryData(keys.devices, [aDevice({}), aDevice({ id: 'd-2', label: 'Phone', approved_by_passkey: false }), aDevice({ id: 'd-3', label: 'Old one', revoked_at: AT })]),
    )
    expect(page).toContain('Laptop (this browser)')
    expect(page.match(/If you did not add this browser/g)).toHaveLength(1)
    expect(page).not.toContain('Old one')
  })
})

describe('the page of reports', () => {
  it('leaves a decision to somebody other than the one who proposed it', () => {
    signIn('Safeguarding focal point')
    const aPolicy = (proposed_by_id: string): ChannelPolicy => ({
      id: `p-${proposed_by_id}`, choice: 'two_adult_franked_e2ee', assessment: 'File 12', status: 'proposed', proposed_by_id, decided_by_id: null, created_at: AT,
    })
    const withPolicy = (by: string) => render('/chat/reports', (client, keys) => client.setQueryData(keys.policies, [aPolicy(by)]))
    expect(withPolicy('a-2')).toContain('Approve')
    expect(withPolicy('a-1')).not.toContain('Approve')
  })
})

import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { signInSession, signOutSession, type SessionIdentity } from '@/lib/session'
import { searchShelfName, shelfName } from '../model/shelfNames'
import { watchWordLists } from './wordList'

const person = (accountId: string): SessionIdentity => ({ memberId: accountId, accountId, name: 'Asha Test', initials: 'AT', role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }] })

const dropped: string[] = []
let stop = () => undefined as void
beforeEach(() => {
  dropped.length = 0
  const kept = [searchShelfName('one'), shelfName('one'), searchShelfName('two'), 'something else']
  vi.stubGlobal('indexedDB', {
    databases: async () => kept.map((name) => ({ name, version: 1 })),
    deleteDatabase: (name: string) => dropped.push(name),
  })
  stop = watchWordLists()
})
afterEach(() => {
  stop()
  vi.unstubAllGlobals()
})

it('leaves no list of words when somebody signs out, whether or not they opened a conversation', async () => {
  signInSession(person('one'))
  await vi.waitFor(() => expect(dropped).toEqual([searchShelfName('two')]))
  dropped.length = 0
  signOutSession()
  await vi.waitFor(() => expect(dropped).toEqual([searchShelfName('one'), searchShelfName('two')]))
})

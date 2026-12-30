import { describe, expect, it } from 'vitest'
import { readersOf, whatLeavingMeans, whoCannotReadYet } from './words'

describe('who cannot read a message that is about to be sent', () => {
  const person = (user_id: string, name: string) => ({ user_id, name, capacity: 'member' as const, is_manager: false, joined_at: '' })
  const device = (id: string, user_id: string, is_revoked = false) => ({ id, user_id, public_key: '', approved_by_passkey: true, confirmed_by_device_id: null, is_revoked })
  const leaf = (device_id: string, leaf_index: number) => ({ device_id, leaf_index })
  const people = [person('me', 'Amani'), person('a', 'Juma'), person('b', 'Rose')]

  it('names nobody when everyone else reads along', () => {
    expect(whoCannotReadYet({ people, devices: [device('d-a', 'a'), device('d-b', 'b')], leaves: [leaf('d-a', 1), leaf('d-b', 2)] }, 'me')).toBeNull()
  })

  it('names who has no browser, who lost it, and who is not let in yet', () => {
    const only = (devices: ReturnType<typeof device>[], leaves: ReturnType<typeof leaf>[]) => whoCannotReadYet({ people, devices: [device('d-a', 'a'), ...devices], leaves: [leaf('d-a', 1), ...leaves] }, 'me')
    for (const words of [only([], []), only([device('d-b', 'b', true)], [leaf('d-b', 2)]), only([device('d-b', 'b')], [])]) {
      expect(words).toMatch(/^\u2068Rose\u2069 cannot read what you write now\./)
    }
  })

  it('names a few and counts the rest', () => {
    const many = (count: number) => whoCannotReadYet({ people: Array.from({ length: count }, (_, at) => person(`p${at}`, `P${at}`)), devices: [], leaves: [] }, 'me')?.replace(/[\u2068\u2069]/g, '')
    expect(many(2)).toContain('P0 and P1 cannot')
    expect(many(4)).toContain('P0, P1, P2 and 1 other person cannot')
    expect(many(9)).toContain('P0, P1, P2 and 6 other people cannot')
  })
})

describe('the question before leaving', () => {
  it.each([true, false])('tells to report first, because the messages cannot be opened afterwards (group: %s)', (isGroup) => {
    expect(whatLeavingMeans(isGroup)).toContain('Report any message you want looked at before you leave.')
  })
})

describe('who can read a concern', () => {
  it('says that a person who was named cannot', () => {
    expect(readersOf({ isNamed: true, hasRoom: false })).toBe('The person you named cannot read it.')
    expect(readersOf({ isNamed: true, hasRoom: true })).toBe('The person you named cannot read it.')
  })

  it('keeps one about a conversation from the people who were in it', () => {
    expect(readersOf({ isNamed: false, hasRoom: true })).toContain('nobody who has been in this conversation can read it')
  })

  it('promises nothing when no name and no conversation was given', () => {
    const words = readersOf({ isNamed: false, hasRoom: false })
    expect(words).toContain('everyone who handles reports can read it')
    expect(words).not.toContain('cannot')
  })
})

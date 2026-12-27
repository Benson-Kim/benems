import { describe, expect, it } from 'vitest'
import { readersOf } from './words'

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

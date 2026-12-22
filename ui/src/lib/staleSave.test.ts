import { describe, expect, it } from 'vitest'
import { changedFields } from './staleSave'

describe('changedFields', () => {
  it('treats reordered arrays with identical items as unchanged even when custom display preserves order', () => {
    const names: Record<string, string> = { 'M-1': 'Kamau', 'M-2': 'Wanjiku' }
    const changes = changedFields(
      { collaborators: ['M-1', 'M-2'] },
      { collaborators: ['M-2', 'M-1'] },
      { collaborators: 'Collaborators' },
      { collaborators: (ids) => ids.map((id) => names[id] ?? id).join(', ') },
    )
    expect(changes).toEqual([])
  })

  it('treats blank and whitespace-only strings as equivalent', () => {
    const changes = changedFields(
      { venue: '   ', title: '  Annual Retreat  ' },
      { venue: '', title: 'Annual Retreat' },
      { venue: 'Venue', title: 'Title' },
    )
    expect(changes).toEqual([])
  })

  it('falls back to plain formatting when a custom display formatter returns empty or whitespace', () => {
    const changes = changedFields(
      { collaborators: [] as string[] },
      { collaborators: ['M-1'] },
      { collaborators: 'Collaborators' },
      { collaborators: (ids) => ids.join(', ') },
    )
    expect(changes).toEqual([
      { key: 'collaborators', label: 'Collaborators', theirs: 'M-1', mine: 'None' },
    ])
  })

  it('disambiguates distinct raw values that format to the same display label', () => {
    const changes = changedFields(
      { ownerId: 'MEM-1' },
      { ownerId: 'MEM-2' },
      { ownerId: 'Owner' },
      { ownerId: () => 'John Kamau' },
    )
    expect(changes).toEqual([
      { key: 'ownerId', label: 'Owner', theirs: 'John Kamau (MEM-2)', mine: 'John Kamau (MEM-1)' },
    ])
  })
})

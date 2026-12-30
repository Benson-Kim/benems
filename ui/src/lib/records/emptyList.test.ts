import { describe, expect, it } from 'vitest'
import { emptyList } from './emptyList'

describe('an empty list', () => {
  it('speaks of filters only when one is set', () => {
    expect(emptyList('events', { search: '', type: '', archived: false, sort: 'name' })).toBe('There are no events to show you yet.')
    expect(emptyList('events', { search: '', archived: true })).toBe('There are no archived events to show you yet.')
    expect(emptyList('events', { search: 'gala', archived: true })).toBe('No archived events match these filters.')
    expect(emptyList('tasks', { mine: true })).toBe('No tasks match these filters.')
    expect(emptyList('schools', { county: 'all' })).toBe('There are no schools to show you yet.')
  })
})

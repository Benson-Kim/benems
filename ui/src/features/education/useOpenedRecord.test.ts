import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { AcademicRecord } from '@/lib/educationTypes'
import { useOpenedRecord } from './useOpenedRecord'

const kept = vi.hoisted(() => ({ state: [] as unknown[], found: null as unknown, setState: vi.fn() }))

vi.mock('react', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react')>()),
  useState: (first: () => unknown) => {
    if (kept.state.length === 0) kept.state.push(first())
    return [kept.state[0], kept.setState]
  },
}))
vi.mock('@/lib/apiMode', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/lib/apiMode')>()), isServerApiMode: true }))
vi.mock('@/lib/educationStore', () => ({ findAcademicRecord: () => kept.found }))

const term = (version: number) => ({ record: { id: 'r1', version } as AcademicRecord, beneficiaryId: 'b1' })

beforeEach(() => {
  kept.state.length = 0
})

describe('useOpenedRecord', () => {
  it('follows the record, keeps it once a correction retires it, and never sets state while rendering', () => {
    kept.found = term(1)
    expect(useOpenedRecord('r1', 'b1')).toEqual(term(1))
    kept.found = term(2)
    expect(useOpenedRecord('r1', 'b1')).toEqual(term(2))
    kept.found = null
    expect(useOpenedRecord('r1', 'b1')).toEqual(term(1))
    expect(kept.setState).not.toHaveBeenCalled()
  })
})

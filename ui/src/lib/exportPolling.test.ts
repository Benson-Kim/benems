import { describe, expect, it } from 'vitest'
import { createExportPolling, MAX_LOOKS } from './exportPolling'

const row = (status: 'ready' | 'queued' | 'processing' | 'awaiting_approval' | 'declined', id = 'x-1') => ({ id, status })
const look = (updatedAt: number, ...rows: ReturnType<typeof row>[]) => ({ rows, updatedAt, failing: false })

describe('looking for finished exports', () => {
  it('waits longer each time while a file is written, up to thirty seconds', () => {
    const polling = createExportPolling()
    expect([1, 2, 3, 4, 5].map((at) => polling.next(look(at, row('queued'))))).toEqual([5_000, 10_000, 20_000, 30_000, 30_000])
  })

  it('gives the same answer when asked again about the same list', () => {
    const polling = createExportPolling()
    polling.next(look(1, row('queued')))
    expect([1, 2, 3].map(() => polling.next(look(2, row('queued'))))).toEqual([10_000, 10_000, 10_000])
  })

  it('starts again when an export moves on, and stops once nothing is waiting', () => {
    const polling = createExportPolling()
    for (const at of [1, 2, 3]) polling.next(look(at, row('queued')))
    expect(polling.next(look(4, row('processing')))).toBe(5_000)
    expect(polling.next(look(5, row('ready'), row('awaiting_approval', 'x-2')))).toBe(30_000)
    expect(polling.next(look(6, row('ready'), row('declined', 'x-2')))).toBe(false)
  })

  it('stops as soon as a look fails', () => {
    const polling = createExportPolling()
    expect(polling.next({ ...look(1, row('queued')), failing: true })).toBe(false)
  })

  it.each(['queued', 'awaiting_approval'] as const)('gives up on an export that stays %s, until it is asked again', (status) => {
    const polling = createExportPolling()
    const answers = Array.from({ length: MAX_LOOKS + 1 }, (_, at) => polling.next(look(at + 1, row(status))))
    expect(answers.slice(0, MAX_LOOKS)).not.toContain(false)
    expect(answers[MAX_LOOKS]).toBe(false)
    polling.restart()
    expect(polling.next(look(MAX_LOOKS + 2, row(status)))).not.toBe(false)
  })
})

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { beneficiaryStore } from './beneficiaryList'
import { addContactLog } from './beneficiaryProfileStore'
import { resetMockData } from './mockStore'
import { setViewAs } from './session'
import { changeBeneficiaryStatus, placeStatusChanges, type StatusChange } from './statusHistory'
import { stubMemoryStorage } from './testStorage'
import { fetchBeneficiaryTimeline } from './timeline'

const johnId = 'BEN-2025-000123'
const john = () => beneficiaryStore.get(johnId)!
const at = (iso: string) => vi.setSystemTime(new Date(iso))

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-12-10T09:00:00Z') })
  stubMemoryStorage()
  setViewAs({ role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }] })
  resetMockData()
})

afterEach(() => {
  setViewAs(null)
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('status changes in the timeline', () => {
  it('starts with the status the person has when a change is entered with an earlier date', async () => {
    await changeBeneficiaryStatus(john(), { status: 'On Hold', date: '2026-12-10', reason: '' })
    at('2026-12-12T09:00:00Z')
    await changeBeneficiaryStatus(john(), { status: 'Inactive', date: '2026-12-05', reason: '' })
    const [first, second] = await fetchBeneficiaryTimeline(john())
    expect(first).toMatchObject({ kind: 'status', date: '2026-12-05', change: { from: 'On Hold', to: 'Inactive', recordedAt: '2026-12-12T09:00:00.000Z' } })
    expect(second).toMatchObject({ kind: 'status', date: '2026-12-10', change: { to: 'On Hold' } })
  })

  it('keeps the day a change took effect among other events when it follows none that is later', async () => {
    addContactLog(johnId, { kind: 'call', date: '2026-12-08', outcome: 'Answered', successful: true, summary: 'Spoke to the guardian.', recordedBy: 'Grace Wanjiku' })
    await changeBeneficiaryStatus(john(), { status: 'On Hold', date: '2026-12-05', reason: '' })
    const events = await fetchBeneficiaryTimeline(john())
    expect(events.slice(0, 2).map((e) => [e.kind, e.date])).toEqual([
      ['engagement', '2026-12-08'],
      ['status', '2026-12-05'],
    ])
  })

  it('never places a change below the one it followed', () => {
    const change = (id: string, date: string): StatusChange => ({ id, date, from: 'Active', to: 'On Hold', staff: '' })
    const placed = placeStatusChanges([change('d', '2026-03-01'), change('c', '2026-01-05'), change('b', '2026-02-01'), change('a', '2026-01-01')])
    expect(placed.map((p) => [p.change.id, p.placedOn])).toEqual([
      ['d', '2026-03-01'],
      ['c', '2026-02-01'],
      ['b', '2026-02-01'],
      ['a', '2026-01-01'],
    ])
  })
})

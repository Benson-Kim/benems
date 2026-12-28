import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { beneficiaryStore, isLaterContact } from './beneficiaryList'
import { addContactLog } from './beneficiaryProfileStore'
import { fetchBeneficiaryOverview } from './beneficiaryOverview'
import { fetchBeneficiaryEngagement, fetchEngagementSummary } from './engagement'
import { resetMockData } from './mockStore'
import { setViewAs } from './session'
import { stubMemoryStorage } from './testStorage'

const johnId = 'BEN-2025-000123'
const purityId = 'BEN-2022-000203'
const at = (iso: string) => vi.setSystemTime(new Date(iso))
const logCall = (date: string, successful = true) =>
  addContactLog(johnId, { kind: 'call', date, outcome: successful ? 'Answered' : 'No answer', successful, summary: 'Call to the guardian.', recordedBy: 'Grace Wanjiku' })

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-12-28T09:00:00Z') })
  stubMemoryStorage()
  setViewAs({ role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }] })
  resetMockData()
})

afterEach(() => {
  setViewAs(null)
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('engagement figures', () => {
  it('count the current month and say which day they were counted', async () => {
    expect(await fetchEngagementSummary()).toMatchObject({ asOf: '2026-12-28', thisMonth: 0, newest: '2025-04-22' })
    logCall('2026-12-27')
    expect(await fetchEngagementSummary()).toMatchObject({ thisMonth: 1, newest: '2026-12-27' })
  })

  it('move on with the calendar of the organization', async () => {
    at('2025-04-30T20:59:00Z')
    expect(await fetchEngagementSummary()).toMatchObject({ asOf: '2025-04-30', thisMonth: 9 })
    at('2025-04-30T21:00:00Z')
    expect(await fetchEngagementSummary()).toMatchObject({ asOf: '2025-05-01', thisMonth: 0 })
  })

  it('count someone as reached for thirty days after the last contact', async () => {
    at('2026-06-01T09:00:00Z')
    const before = (await fetchEngagementSummary()).noRecentContact
    logCall('2026-06-01')
    expect((await fetchEngagementSummary()).noRecentContact).toBe(before - 1)
    at('2026-07-02T09:00:00Z')
    expect((await fetchEngagementSummary()).noRecentContact).toBe(before)
  })
})

describe('last contact', () => {
  it('uses the date on the record when the log has no entry for it', async () => {
    at('2025-04-25T09:00:00Z')
    const purity = beneficiaryStore.get(purityId)!
    expect(await fetchBeneficiaryEngagement(purity)).toMatchObject({ rows: [], lastContact: '2025-03-27', daysSinceContact: 29, overdue: false })
    at('2025-05-25T09:00:00Z')
    expect((await fetchBeneficiaryOverview(purity)).attention[0]).toBe('No contact in 59 days. Contact is due every 30 days.')
  })

  it('says nothing was recorded only when neither the record nor the log has a contact', async () => {
    const unreached = beneficiaryStore.create({
      name: 'Never Reached', initials: 'NR', stage: 'Secondary student', school: 'Kaaga Boys', level: 'Form 1', county: 'Meru', caseOwner: '', status: 'Active', lastContact: 'No contact yet',
    })
    expect(await fetchBeneficiaryEngagement(unreached)).toMatchObject({ lastContact: null, daysSinceContact: null, overdue: true })
  })

  it('ignores attempts that reached nobody', async () => {
    logCall('2026-12-27', false)
    expect(await fetchBeneficiaryEngagement(beneficiaryStore.get(johnId)!)).toMatchObject({ lastContact: '2025-04-18' })
  })

  it('moves only to a later day', () => {
    expect(isLaterContact({ lastContact: '18 Apr 2025' }, '2025-04-17')).toBe(false)
    expect(isLaterContact({ lastContact: '18 Apr 2025' }, '2025-04-18')).toBe(false)
    expect(isLaterContact({ lastContact: '18 Apr 2025' }, '2025-04-19')).toBe(true)
    expect(isLaterContact({ lastContact: 'No contact yet' }, '2020-01-01')).toBe(true)
  })
})

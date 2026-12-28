import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { beneficiaryStore, currentBeneficiaries } from './beneficiaryList'
import { fetchDashboardSummary, type DashboardSummary } from './dashboard'
import { resetMockData } from './mockStore'
import { setViewAs } from './session'
import { changeBeneficiaryStatus, fetchStatusHistory, saveBeneficiaryDetails } from './statusHistory'
import { stubMemoryStorage } from './testStorage'

const johnId = 'BEN-2025-000123'
const john = () => beneficiaryStore.get(johnId)!

async function summary(): Promise<DashboardSummary> {
  const data = await fetchDashboardSummary()
  if (!data) throw new Error('expected caseload figures')
  return data
}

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

describe('people who need attention', () => {
  it('says how many there are and starts with the longest without contact', async () => {
    const { followUps } = await summary()
    expect(followUps.rows.map((b) => b.name)).toEqual(['Kevin Ochieng', 'Brian Mutua', 'Purity Karimi', 'Joyce Atieno'])
    expect(followUps.total).toBe(4)
    expect(followUps.byStatus).toEqual([
      { status: 'Needs Follow-up', count: 3 },
      { status: 'On Hold', count: 1 },
    ])
  })

  it('puts someone nobody has reached first and keeps the full count when the list is cut', async () => {
    const waiting = { stage: 'Secondary student', school: 'Kaaga Boys', level: 'Form 1', county: 'Meru', caseOwner: '', initials: 'TT', status: 'On Hold' } as const
    beneficiaryStore.create({ ...waiting, name: 'Recently Reached', lastContact: '27 Dec 2026' })
    beneficiaryStore.create({ ...waiting, name: 'Never Reached', lastContact: 'No contact yet' })
    const { followUps } = await summary()
    expect(followUps.rows[0].name).toBe('Never Reached')
    expect(followUps.rows).toHaveLength(5)
    expect(followUps.total).toBe(6)
    expect(followUps.rows.map((b) => b.name)).not.toContain('Recently Reached')
  })
})

describe('caseload by owner', () => {
  it('adds up to everyone, with people without an owner last', async () => {
    const { byCaseOwner, total } = await summary()
    expect(byCaseOwner.reduce((sum, item) => sum + item.count, 0)).toBe(total)
    expect(byCaseOwner.at(-1)).toEqual({ label: 'No case owner', count: currentBeneficiaries().filter((b) => !b.caseOwner).length })
  })
})

describe('recent activity', () => {
  it('is newest first', async () => {
    const dates = (await summary()).recentActivity.map((a) => a.dateIso)
    expect(dates.length).toBeGreaterThan(1)
    expect(dates).toEqual(dates.toSorted().reverse())
  })

  it('shows a status changed in the edit form, in the feed and in the history', async () => {
    await saveBeneficiaryDetails(john(), { status: 'On Hold' })
    expect((await summary()).recentActivity[0]).toMatchObject({ beneficiaryId: johnId, action: 'Status changed to On Hold', when: '28 Dec 2026' })
    expect((await fetchStatusHistory(johnId))[0]).toMatchObject({ from: 'Active', to: 'On Hold', date: '2026-12-28' })
  })

  it('shows a status changed with a date and a reason once', async () => {
    await changeBeneficiaryStatus(john(), { status: 'Inactive', date: '2026-12-27', reason: 'Moved away' })
    const changes = (await summary()).recentActivity.filter((a) => a.beneficiaryId === johnId && a.action.startsWith('Status changed'))
    expect(changes).toHaveLength(1)
    expect(changes[0].when).toBe('28 Dec 2026')
  })

  it('starts with the status the person has, also after a change dated earlier', async () => {
    await changeBeneficiaryStatus(john(), { status: 'On Hold', date: '2026-12-28', reason: '' })
    await changeBeneficiaryStatus(john(), { status: 'Inactive', date: '2026-12-20', reason: '' })
    const [first, second] = (await summary()).recentActivity
    expect([first.action, second.action]).toEqual(['Status changed to Inactive', 'Status changed to On Hold'])
    expect(john().status).toBe('Inactive')
  })

  it('keeps the newest change on a day with more changes than fit, whoever was changed first', async () => {
    const active = currentBeneficiaries().filter((b) => b.status === 'Active')
    expect(active.length).toBeGreaterThan(8)
    for (const [i, b] of active.entries()) {
      vi.setSystemTime(new Date(Date.UTC(2026, 11, 28, 9, i)))
      await saveBeneficiaryDetails(b, { status: 'On Hold' })
    }
    vi.setSystemTime(new Date('2026-12-28T12:00:00Z'))
    const [first] = active
    await saveBeneficiaryDetails(beneficiaryStore.get(first.id)!, { status: 'Inactive' })
    const { recentActivity } = await summary()
    expect(recentActivity.slice(0, 3).map((a) => a.beneficiaryId)).toEqual([first.id, active.at(-1)!.id, active.at(-2)!.id])
  })

  it('records nothing when an edit keeps the status', async () => {
    const before = await fetchStatusHistory(johnId)
    await saveBeneficiaryDetails(john(), { county: 'Meru', status: john().status })
    expect(await fetchStatusHistory(johnId)).toEqual(before)
  })

  it('hides changes at schools outside the reader’s scope', async () => {
    await saveBeneficiaryDetails(john(), { status: 'On Hold' })
    setViewAs({ role: 'Records steward', scope: [{ kind: 'SCHOOL', schoolName: 'Kaaga Girls' }] })
    expect((await summary()).recentActivity.map((a) => a.beneficiaryId)).not.toContain(johnId)
  })
})

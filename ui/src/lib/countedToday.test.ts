import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { authApi } from './authApi'
import { downloadExport, fetchExports, requestExport, resetExportsForTests } from './exports'
import { fetchGraduateSummary, windowStart } from './graduates'
import { resetMockData } from './mockStore'
import { fetchPublicProjection } from './publicProjection'
import { fetchReportLabels } from './reportLabels'
import { fetchReportFile, fetchReports, fetchReportSummary } from './reports'
import { fetchCommunicationSummary } from './schoolCommunications'
import { setViewAs } from './session'
import { stubMemoryStorage } from './testStorage'

const at = (iso: string) => vi.setSystemTime(new Date(iso))

beforeEach(async () => {
  vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-12-28T09:00:00Z') })
  stubMemoryStorage()
  setViewAs({ role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }] })
  resetMockData()
  resetExportsForTests()
  await authApi.verifyStepUp({ kind: 'totp', code: '123456' })
})

afterEach(() => {
  setViewAs(null)
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('pages that count when they are opened', () => {
  it('date the reports and their files today', async () => {
    const { rows } = await fetchReports({ search: '', area: 'all', page: 1, pageSize: 50 })
    expect(rows.find((r) => r.id === 'RPT-01')?.period).toBe('As of 28 Dec 2026')
    expect((await fetchReportSummary()).asOf).toBe('2026-12-28')
    expect(await fetchReportFile('RPT-01')).toMatchObject({ fileBase: 'beneficiary-roster-2026-12-28', subtitle: 'Beneficiaries · As of 28 Dec 2026' })
  })

  it('keep an export for a day from the moment it is made', async () => {
    const made = await requestExport({ kindId: 'graduate-list', purpose: 'Figures for the board' })
    expect(made).toMatchObject({ snapshotAt: '2026-12-28T09:00:00.000Z', expiresAt: '2026-12-29T09:00:00.000Z', state: 'Ready' })
    expect((await downloadExport(made.id)).subtitle).toContain('snapshot 28 Dec 2026, 12:00 EAT')
    at('2026-12-29T09:00:00Z')
    expect((await fetchExports()).find((t) => t.id === made.id)?.state).toBe('Expired')
  })

  it('count the graduate update window back from today', async () => {
    expect(windowStart(90)).toBe('2026-09-29')
    expect((await fetchGraduateSummary(90)).coverage.covered).toBe(0)
    at('2025-04-25T09:00:00Z')
    expect(windowStart(90)).toBe('2025-01-25')
    expect((await fetchGraduateSummary(90)).coverage.covered).toBeGreaterThan(0)
  })

  it('call a follow-up overdue once its day has passed', async () => {
    at('2025-04-28T09:00:00Z')
    const before = (await fetchCommunicationSummary()).followUpsOverdue
    at('2025-04-29T09:00:00Z')
    expect((await fetchCommunicationSummary()).followUpsOverdue).toBe(before + 1)
  })

  it('carry a complete label just after midnight, when the universal date is still the day before', async () => {
    at('2026-12-27T21:30:00Z')
    expect(await fetchPublicProjection()).toMatchObject({ asOf: '2026-12-28', generatedAt: '2026-12-27T21:30:00.000Z' })
    const { rows } = await fetchReportLabels()
    expect(rows.length).toBeGreaterThan(0)
    expect(rows.flatMap((r) => r.problems)).toEqual([])
    expect(new Set(rows.map((r) => r.asOf))).toEqual(new Set(['2026-12-28']))
  })
})

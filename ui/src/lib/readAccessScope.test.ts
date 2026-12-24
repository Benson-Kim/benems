import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchProgress, fetchProgressSummary, observationCount } from './academicProgress'
import { fetchDashboardSummary } from './dashboard'
import { fetchBeneficiaryProgress, fetchEducationProgress, fetchEducationSummary, getProgressRows } from './educationProgress'
import { allEngagementRows, fetchEngagements, fetchEngagementSummary } from './engagement'
import { UserFacingError } from './errors'
import { fetchGraduates, fetchGraduateSummary, graduateRows } from './graduates'
import { beneficiaryStore } from './beneficiaryList'
import type { DutyScope } from './missionTypes'
import { applicationCount, fetchScholarshipApplications } from './scholarships'
import { fetchCommunicationSummary, fetchCommunications } from './schoolCommunications'
import { setViewAs, signOutSession } from './session'
import { fetchSettings } from './settings'
import { fetchTeam, taskOwners } from './team'
import { volunteerRows } from './volunteers'
import { surveyCount, surveyGraduates, surveysFor } from './surveys'
import { stubMemoryStorage } from './testStorage'
import { transcriptCount } from './transcripts'

const org: DutyScope[] = [{ kind: 'ORGANIZATION' }]
const school = (schoolName: string): DutyScope[] => [{ kind: 'SCHOOL', schoolName }]
const as = (role: string, scope: DutyScope[]) => setViewAs({ role, scope })

const progressQuery = { search: '', state: 'all' as const, page: 1, pageSize: 100 }
const educationQuery = { search: '', school: 'all', trend: 'all' as const, reportCard: 'all' as const, page: 1, pageSize: 100 }
const engagementQuery = { search: '', type: 'all' as const, staff: 'all', page: 1, pageSize: 100 }
const graduateQuery = { search: '', status: 'all' as const, enrolment: 'all' as const, page: 1, pageSize: 100 }

beforeEach(() => {
  stubMemoryStorage()
})

afterEach(() => {
  setViewAs(null)
  vi.unstubAllGlobals()
})

describe('education reads need the Education section', () => {
  it('refuses page fetches and returns nothing for helpers without access', async () => {
    as('Event coordinator', org)
    await expect(fetchProgress(progressQuery)).rejects.toBeInstanceOf(UserFacingError)
    await expect(fetchProgressSummary()).rejects.toBeInstanceOf(UserFacingError)
    await expect(fetchEducationProgress(educationQuery)).rejects.toBeInstanceOf(UserFacingError)
    await expect(fetchEducationSummary()).rejects.toBeInstanceOf(UserFacingError)
    expect(getProgressRows()).toEqual([])
    const someone = beneficiaryStore.list()[0]
    expect(await fetchBeneficiaryProgress(someone)).toBeNull()
  })

  it('narrows a school-scoped liaison to the schools in scope', async () => {
    as('System Admin', org)
    const all = getProgressRows()
    const target = all[0].beneficiary.school
    expect(all.some((r) => r.beneficiary.school !== target)).toBe(true)

    as('School liaison', school(target))
    const page = await fetchEducationProgress(educationQuery)
    expect(page.total).toBeGreaterThan(0)
    expect(page.rows.every((r) => r.beneficiary.school === target)).toBe(true)
    expect(getProgressRows().every((r) => r.beneficiary.school === target)).toBe(true)
  })

  it('lets a caller read through its own section explicitly', () => {
    as('School representative', school('Kaaga Girls'))
    expect(getProgressRows()).toEqual([])
    const viaSchools = getProgressRows(['Schools'])
    expect(viaSchools.length).toBeGreaterThan(0)
    expect(viaSchools.every((r) => r.beneficiary.school === 'Kaaga Girls')).toBe(true)
  })

  it('counts observations only for readers of education records', () => {
    as('System Admin', org)
    const graduateId = graduateRows()[0].id
    const total = observationCount(graduateId)
    as('Event coordinator', org)
    expect(observationCount(graduateId)).toBe(0)
    as('Records steward', org)
    expect(observationCount(graduateId)).toBe(total)
  })
})

describe('engagement and graduate reads need the Beneficiaries section', () => {
  it('refuses fetches without access', async () => {
    as('Event coordinator', org)
    await expect(fetchEngagements(engagementQuery)).rejects.toBeInstanceOf(UserFacingError)
    await expect(fetchEngagementSummary()).rejects.toBeInstanceOf(UserFacingError)
    await expect(fetchGraduates(graduateQuery)).rejects.toBeInstanceOf(UserFacingError)
    await expect(fetchGraduateSummary(90)).rejects.toBeInstanceOf(UserFacingError)
    expect(allEngagementRows()).toEqual([])
    expect(graduateRows()).toEqual([])
  })

  it('shows a school-scoped mentor only engagements at schools in scope', async () => {
    as('Mentor or survey coordinator', school('Kaaga Boys'))
    const page = await fetchEngagements(engagementQuery)
    expect(page.total).toBeGreaterThan(0)
    expect(page.rows.every((r) => r.beneficiary.school === 'Kaaga Boys')).toBe(true)
  })

  it('lets reporting staff read graduates for aggregate projections only', async () => {
    as('Content editor', org)
    expect(graduateRows().length).toBeGreaterThan(0)
    expect(graduateRows(['Beneficiaries'])).toEqual([])
    await expect(fetchGraduates(graduateQuery)).rejects.toBeInstanceOf(UserFacingError)
  })
})

describe('dashboard', () => {
  it('needs the Dashboard section', async () => {
    as('Graduate', [])
    await expect(fetchDashboardSummary()).rejects.toBeInstanceOf(UserFacingError)
  })

  it('zeroes beneficiary metrics for staff without Beneficiaries access', async () => {
    as('Event coordinator', org)
    const summary = await fetchDashboardSummary()
    expect(summary.total).toBe(0)
    expect(summary.byCaseOwner).toEqual([])
    expect(summary.byStatus).toEqual([])
    expect(summary.followUps).toEqual([])
    expect(summary.recentActivity).toEqual([])
  })

  it('counts only beneficiaries at schools in scope', async () => {
    as('System Admin', org)
    const everyone = await fetchDashboardSummary()
    as('Mentor or survey coordinator', school('Kaaga Boys'))
    const scoped = await fetchDashboardSummary()
    const atKaagaBoys = beneficiaryStore.list().filter((b) => !b.archivedAt && b.school === 'Kaaga Boys').length
    expect(scoped.total).toBe(atKaagaBoys)
    expect(scoped.total).toBeLessThan(everyone.total)
  })
})

describe('record counts used by delete-impact lists', () => {
  it('report zero to staff who cannot read the graduate', () => {
    as('System Admin', org)
    const graduateId = surveyGraduates()[0].id
    expect(surveyCount(graduateId)).toBeGreaterThan(0)
    expect(transcriptCount(graduateId)).toBeGreaterThan(0)
    as('Event coordinator', org)
    expect(surveyCount(graduateId)).toBe(0)
    expect(transcriptCount(graduateId)).toBe(0)
    expect(applicationCount(graduateId)).toBe(0)
  })

  it('refuses survey reads of another graduate without preview rights', () => {
    as('Records steward', org)
    expect(() => surveysFor(surveyGraduates()[0].id)).toThrow(UserFacingError)
  })
})

describe('scholarship applications follow school scope', () => {
  it('lists only applicants at the schools a school-scoped reader holds', async () => {
    as('System Admin', org)
    const all = await fetchScholarshipApplications({ search: '', cycle: 'all', state: 'all', page: 1, pageSize: 500 })
    expect(all.total).toBeGreaterThan(0)
    const schoolOf = (id: string) => beneficiaryStore.get(id)?.school ?? ''
    const target = schoolOf(all.rows[0].graduateId)
    const elsewhere = all.rows.filter((r) => schoolOf(r.graduateId) !== target)

    as('School liaison', school(target))
    const scoped = await fetchScholarshipApplications({ search: '', cycle: 'all', state: 'all', page: 1, pageSize: 500 })
    expect(scoped.total).toBeGreaterThan(0)
    expect(scoped.total).toBeLessThan(all.total)
    expect(scoped.rows.every((r) => schoolOf(r.graduateId) === target)).toBe(true)
    for (const r of elsewhere) expect(applicationCount(r.graduateId)).toBe(0)
  })
})

describe('team, volunteer, settings and school reads need their sections', () => {
  it('returns no volunteer rows to someone without Team or Reports access', () => {
    as('School liaison', org)
    expect(volunteerRows()).toEqual([])
    as('Content editor', org)
    expect(volunteerRows().length).toBeGreaterThan(0)
  })

  it('limits task owners and team task counts to tasks the person may list', async () => {
    as('Mission coordinator', [{ kind: 'EVENT', eventId: 'MT-2027' }])
    expect(taskOwners()).not.toContain('TM-10')
    const team = await fetchTeam()
    expect(team.members.find((m) => m.id === 'TM-10')?.openTasks).toBe(0)
    const scopedTotal = team.summary.allTasks

    as('Mission coordinator', org)
    expect(taskOwners()).toContain('TM-10')
    const all = await fetchTeam()
    expect(all.members.find((m) => m.id === 'TM-10')?.openTasks).toBeGreaterThan(0)
    expect(all.summary.allTasks).toBeGreaterThan(scopedTotal)
  })

  it('returns no settings to a signed-out session', async () => {
    expect((await fetchSettings()).length).toBeGreaterThan(0)
    signOutSession()
    expect(await fetchSettings()).toEqual([])
  })

  it('returns no school communications without the Schools section', async () => {
    as('Event coordinator', org)
    expect(await fetchCommunications({ search: '', status: 'all', kind: 'all', liaison: 'all', page: 1, pageSize: 100 })).toEqual({ rows: [], total: 0 })
    expect((await fetchCommunicationSummary()).activeTotal).toBe(0)
  })
})

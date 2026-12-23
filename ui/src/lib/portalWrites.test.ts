import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { addProfileActivity, addSelfServiceDocument, purgeBeneficiaryProfile, resetBeneficiaryProfileStore } from './beneficiaryProfileStore'
import { purgeEducationBucket, resetEducationStore } from './educationStore'
import { UserFacingError, StepUpRequiredError } from './errors'
import { downloadExport, requestExport, resetExports, resetExportsForTests } from './exports'
import { purgeFamilyState, resetFamilyStore } from './familyStore'
import { markMessageRead, archiveMessage, fetchMessages, queueMessage } from './messages'
import { assertPortalGraduateAccess, assertPortalGraduateWrite } from './portal'
import { setViewAs, signInSession } from './session'
import { changeApplication, myApplications, sendApplication, startApplication } from './myScholarships'
import { applicationCase, createApplication } from './scholarships'
import { stubMemoryStorage } from './testStorage'
import { authApi } from './authApi'
import { purgeStatusHistory, resetStatusHistory } from './statusHistory'
import { submitSurvey, surveyGraduates, surveysFor } from './surveys'
import { teamMemberStore } from './teamMembers'
import { beneficiaryStore } from './beneficiaryList'
import { uploadTranscript } from './transcripts'

const graduateId = () => surveyGraduates()[0].id
const otherGraduateId = () => surveyGraduates()[1].id

/** Links the mock Graduate identity (TM-04) to a portal graduate profile. */
function linkGraduateMember(id: string) {
  const member = teamMemberStore.get('TM-04')
  if (!member) throw new Error('TM-04 missing from the seed')
  teamMemberStore.update('TM-04', member.version, { graduateId: id })
}

const answersFor = (id: string) => {
  const survey = surveysFor(id).find((s) => !s.collectedOn)
  if (!survey) throw new Error('No open survey in the seed')
  const answers = Object.fromEntries(survey.instrument.questions.map((q) => [q.id, q.kind === 'scale' ? '4' : 'Going well']))
  return { survey, answers }
}

beforeEach(() => {
  stubMemoryStorage()
})

afterEach(() => {
  setViewAs(null)
  vi.unstubAllGlobals()
})

describe('portal preview is read-only', () => {
  it('refuses survey, transcript, document and inbox writes from a staff previewer', async () => {
    const id = graduateId()
    const { survey, answers } = answersFor(id)
    await expect(submitSurvey(id, survey.id, survey.version, answers)).rejects.toThrow(/read-only/)
    await expect(
      uploadTranscript(id, { institution: 'Moi University', year: 2025, period: 'Semester 1', file: { name: 't.pdf', size: 1000, type: 'application/pdf' } } as never),
    ).rejects.toThrow(/read-only/)
    expect(() => addSelfServiceDocument(id, { name: 'Doc', category: 'Academic', uploadedBy: 'Staff', date: '1 Jan 2026', size: '1 KB' })).toThrow(
      /read-only/,
    )
    await expect(markMessageRead(id, 'MSG-0001', 1, true)).rejects.toThrow(/read-only/)
    await expect(archiveMessage(id, 'MSG-0001', 1)).rejects.toThrow(/read-only/)
  })

  it('refuses to start, change or send a scholarship application from a staff previewer', async () => {
    const id = graduateId()
    await expect(startApplication(id, { cycle: 'PSS 2025', course: 'BSc Nursing' })).rejects.toThrow(/read-only/)
    await expect(changeApplication(id, 'APP-25-001', 1, { course: 'BSc Nursing', note: 'Fixed campus' })).rejects.toThrow(/read-only/)
    await expect(sendApplication(id, 'APP-25-001', 1)).rejects.toThrow(/read-only/)
  })

  it('records the signed-in person as the author of an application change', async () => {
    const id = 'KH-0430'
    linkGraduateMember(id)
    signInSession({ memberId: 'TM-04', name: 'Signed In Graduate', initials: 'SG', role: 'Graduate', scope: [] })
    const draft = myApplications(id).find((a) => a.id === 'APP-25-007')
    if (!draft) throw new Error('APP-25-007 missing from the seed')
    const saved = await changeApplication(id, draft.id, draft.version, { course: draft.course, note: 'Corrected campus' })
    expect(applicationCase(saved.id)?.revisions.at(-1)?.by).toBe('Signed In Graduate')
  })

  it('still lets staff manage their own inbox', async () => {
    const row = await markMessageRead('VOL-001', 'MSG-0001', 1, true)
    expect(row.read).toBe(true)
  })

  it('lets the owning graduate submit their own survey but not another graduate’s', async () => {
    const id = graduateId()
    linkGraduateMember(id)
    setViewAs({ role: 'Graduate', scope: [] })
    expect(() => assertPortalGraduateWrite(id, 'portal.survey.submit')).not.toThrow()
    const { survey, answers } = answersFor(id)
    const sent = await submitSurvey(id, survey.id, survey.version, answers)
    expect(sent.collectedOn).not.toBeNull()

    expect(() => assertPortalGraduateWrite(otherGraduateId(), 'portal.survey.submit')).toThrow(UserFacingError)
    expect(() => addProfileActivity(otherGraduateId(), { date: '2026-01-01', title: 'x', actor: 'x' })).toThrow(UserFacingError)
  })
})

describe('exports authorization', () => {
  afterEach(() => resetExportsForTests())

  it('requires export.request to request or download an export', async () => {
    setViewAs({ role: 'Content editor', scope: [{ kind: 'ORGANIZATION' }] })
    await expect(requestExport({ kindId: 'graduate-list', purpose: 'Quarterly board review' })).rejects.toBeInstanceOf(UserFacingError)
    await expect(downloadExport('EXP-0001')).rejects.toBeInstanceOf(UserFacingError)
  })

  it('needs a recent step-up MFA check to create or download a snapshot', async () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    const input = { kindId: 'graduate-list', purpose: 'Quarterly board review' }
    await expect(requestExport(input)).rejects.toBeInstanceOf(StepUpRequiredError)
    await authApi.verifyStepUp({ kind: 'totp', code: '123456' })
    const ticket = await requestExport(input)
    await expect(downloadExport(ticket.id)).resolves.toMatchObject({ title: ticket.kind })
  })

  it('limits resetExports to settings.reset', () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    expect(() => resetExports()).toThrow(UserFacingError)
    setViewAs(null)
    expect(() => resetExports()).not.toThrow()
  })
})

describe('purges and resets', () => {
  it('limits store resets to settings.reset', () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    for (const reset of [resetBeneficiaryProfileStore, resetFamilyStore, resetEducationStore, resetStatusHistory]) {
      expect(() => reset()).toThrow(UserFacingError)
    }
    setViewAs({ role: 'Technical operator', scope: [{ kind: 'ORGANIZATION' }] })
    for (const reset of [resetBeneficiaryProfileStore, resetFamilyStore, resetEducationStore, resetStatusHistory]) {
      expect(() => reset()).not.toThrow()
    }
  })

  it('limits per-beneficiary purges to beneficiary.delete within scope', () => {
    setViewAs({ role: 'Scholarship coordinator', scope: [{ kind: 'ORGANIZATION' }] })
    for (const purge of [purgeBeneficiaryProfile, purgeFamilyState, purgeEducationBucket, purgeStatusHistory]) {
      expect(() => purge('BEN-2025-000124')).toThrow(UserFacingError)
    }
    setViewAs({ role: 'Records steward', scope: [{ kind: 'SCHOOL', schoolName: 'Kaaga Boys' }] })
    expect(() => purgeFamilyState('BEN-2025-000124')).toThrow(/outside your assigned/)
    setViewAs({ role: 'Records steward', scope: [{ kind: 'SCHOOL', schoolName: 'Kaaga Girls' }] })
    expect(() => purgeFamilyState('BEN-2025-000124')).not.toThrow()
  })
})

describe('expired graduate grants', () => {
  const signInGraduate = (grantExpiresAt: string) =>
    signInSession({ memberId: 'TM-04', name: 'Graduate', initials: 'G', role: 'Graduate', scope: [], grantExpiresAt })

  it('refuses scholarship applications and portal access from a graduate whose grant has expired', async () => {
    const id = graduateId()
    linkGraduateMember(id)
    signInGraduate('2020-01-01T00:00:00Z')
    await expect(createApplication({ graduateId: id, cycle: 'PSS 2025', course: 'BSc Nursing' })).rejects.toThrow(/grant has expired/)
    expect(() => assertPortalGraduateAccess(id)).toThrow(/grant has expired/)
  })

  it('still lets the graduate open their own portal while the grant is live', () => {
    const id = graduateId()
    linkGraduateMember(id)
    signInGraduate('2099-01-01T00:00:00Z')
    expect(() => assertPortalGraduateAccess(id)).not.toThrow()
  })
})


describe('portal preview stays inside the previewer’s scope', () => {
  it('lets a school-scoped coordinator preview graduates at that school only, and never a staff inbox', async () => {
    const inScope = graduateId()
    const school = beneficiaryStore.get(inScope)?.school ?? ''
    const outside = surveyGraduates().find((g) => (beneficiaryStore.get(g.id)?.school ?? '') !== school)
    expect(outside).toBeDefined()
    setViewAs({ role: 'Scholarship coordinator', scope: [{ kind: 'SCHOOL', schoolName: school }] })
    expect(() => assertPortalGraduateAccess(inScope)).not.toThrow()
    expect(() => assertPortalGraduateAccess(outside!.id)).toThrow(UserFacingError)
    const query = { view: 'inbox' as const, page: 1, pageSize: 10 }
    await expect(fetchMessages({ ...query, recipientId: outside!.id })).rejects.toThrow('You can only access your own inbox.')
    await expect(fetchMessages({ ...query, recipientId: 'TM-0003' })).rejects.toThrow('You can only access your own inbox.')
  })
})

describe('notifications', () => {
  it('refuses a notice to someone with no inbox here, even from a workflow role', async () => {
    setViewAs({ role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }] })
    await expect(queueMessage('NOBODY-404', 'event_updated', 'EV-1')).rejects.toThrow('no recipient with an inbox')
  })
})

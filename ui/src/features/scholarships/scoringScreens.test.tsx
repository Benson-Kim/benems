import type { ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { scholarshipKeys } from './api/keys'
import { rubricsApi } from './api/rubricsApi'
import { CohortHistogram } from './components/CohortHistogramDrawer'
import { ContestCard } from './components/ContestsPanel'
import { CycleManagement } from './components/CycleManagementPanel'
import { CycleRules } from './components/CycleRules'
import { Eligibility } from './components/PortalEligibilityDrawer'
import { AmendmentCard } from './components/RubricAmendments'
import { WeightTotal } from './components/RulesEditor'
import { Shortlist } from './components/ShortlistPanel'
import { useRulesWrite } from './hooks/useRubrics'
import { hookOnce, settled } from './testHooks'
import { aContest, aCycle, anAmendment, aResult, aRubric, aShortlist, aStanding, someFacts, someRules, theRubrics } from './testRules'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

function render(node: ReactNode, fill: (client: QueryClient) => void = () => undefined) {
  const client = new QueryClient()
  fill(client)
  return renderToStaticMarkup(<QueryClientProvider client={client}>{node}</QueryClientProvider>)
}

const CYCLE = 'cycle-1'
const withRubrics = (found: ReturnType<typeof theRubrics>) => (client: QueryClient) => client.setQueryData(scholarshipKeys.rubrics(CYCLE), found)
const opened = aCycle({ state: 'OPEN', active_rubric_version_id: 'rubric-1' })
const inForce = aRubric({ status: 'frozen', frozen_at: '2026-03-02T08:00:00Z', can_open: false })

beforeEach(() => {
  stubMemoryStorage()
  signInSession({ memberId: 'member-1', name: 'Amani Test', initials: 'AT', role: 'Scholarship coordinator', scope: [{ kind: 'ORGANIZATION' }] })
})
afterEach(() => {
  signOutSession()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('the rules of a cycle that has not opened', () => {
  const rules = (found: ReturnType<typeof theRubrics>) => render(<CycleRules cycle={aCycle()} />, withRubrics(found))

  it('can be opened by somebody who did not write them', () => {
    const html = rules(theRubrics([aRubric()]))
    expect(html).toContain('Open PSS 2026')
    expect(html).toContain('10,000 of 10,000 basis points')
  })

  it('cannot be opened by their author, or by somebody with a conflict, who is offered no preview either', () => {
    expect(rules(theRubrics([aRubric({ is_mine: true, can_open: false })]))).toMatch(/someone else has to open the cycle/)
    const conflicted = rules(theRubrics([aRubric({ can_open: false })], { has_conflict: true }))
    expect(conflicted).toMatch(/You have a conflict of interest/)
    expect(conflicted).not.toContain('See the effect on applicants')
  })

  it('are read-only for somebody who may not write them', () => {
    const html = rules(theRubrics([aRubric()], { can_manage: false }))
    expect(html).toContain('Record status is Active')
    expect(html).not.toMatch(/<form|Save draft/)
  })
})

describe('the rules of an open cycle', () => {
  it('are only read, and changed through a proposal', () => {
    const html = render(<CycleRules cycle={opened} />, (client) => {
      withRubrics(theRubrics([inForce]))(client)
      client.setQueryData(scholarshipKeys.amendments(CYCLE), { items: [anAmendment()], can_manage: true, has_conflict: false })
    })
    expect(html).toContain('In force')
    expect(html).toContain('Propose a change')
    expect(html).not.toContain('Save draft')
  })

  it('show no proposal to somebody with a conflict', () => {
    const html = render(<CycleRules cycle={opened} />, (client) => {
      withRubrics(theRubrics([inForce], { has_conflict: true }))(client)
      client.setQueryData(scholarshipKeys.amendments(CYCLE), { items: [], can_manage: true, has_conflict: true })
    })
    expect(html).toMatch(/changes to its rules are closed to you/)
    expect(html).not.toContain('Propose a change')
  })

  it('take a second person to approve a change, and hide small counts', () => {
    const card = (can_approve: boolean) => render(<AmendmentCard cycle={opened} amendment={anAmendment({ can_approve })} facts={someFacts} canManage />)
    expect(card(true)).toContain('Approve change')
    expect(card(true)).toMatch(/Applications judged.*?>12<.*?Would become eligible.*?>Hidden</)
    expect(card(false)).not.toContain('Approve change')
    expect(card(false)).toMatch(/someone else has to approve it/)
  })
})

it('opens a draft cycle from its rules, never from the list', () => {
  const html = render(<CycleManagement onRules={() => undefined} />, (client) =>
    client.setQueryData(scholarshipKeys.cycles, { pages: [{ items: [aCycle(), { ...opened, id: 'cycle-2', label: 'PSS 2025' }], next_cursor: null }], pageParams: [null] }),
  )
  expect(html).toContain('Rules and opening')
  expect(html).not.toContain('aria-label="Open PSS 2026"')
  expect(html).toContain('aria-label="Close PSS 2025"')
})

it.each([
  [10_000, 'All of it is given out.'],
  [9_500, '500 left to give.'],
  [10_250, '250 too many.'],
])('says what weights of %i are missing', (total, note) => {
  expect(render(<WeightTotal total={total} />)).toContain(note)
})

it('hides the counts a histogram may not tell', () => {
  const band = { band: 'NATIONAL' as const, people: 9, eligible: null, needs_verification: 0, ineligible: null, scores: [null, 0, 0, 0, 7] }
  const html = render(<CohortHistogram preview={{ cohort: 'APPLICANTS', people: 9, bands: [band], is_partial: false }} />)
  expect(html).toContain('Eligible: Hidden. Needs checking: 0. Not eligible: Hidden.')
  expect(html).toMatch(/0 to 20%.*Hidden.*80 to 100%.*7/)
})

describe('the shortlist', () => {
  const shortlist = (page: ReturnType<typeof aShortlist>) =>
    render(<Shortlist cycle={opened} />, (client) => {
      withRubrics(theRubrics([inForce]))(client)
      client.setQueryData(scholarshipKeys.shortlist(CYCLE), { pages: [page], pageParams: [0] })
    })

  it('ranks and explains scores for somebody who may see them all', () => {
    const html = shortlist(aShortlist())
    expect(html).toMatch(/1\.<\/span>Amani Test/)
    expect(html).toContain('82.5%')
    expect(html).toContain('Complete papers: 82.5% of a weight of 100%')
    expect(html).not.toContain('role="note"')
  })

  it('says that the details of an erased person’s result were removed, and shows no zeros for them', () => {
    const html = shortlist(aShortlist({ items: [aStanding({ details_removed: true, parameter_scores: [], reason_codes: [] })] }))
    expect(html).toContain('were removed with this person’s data')
    expect(html).toContain('82.5%')
    expect(html).not.toMatch(/How the score is made up|Verified facts/)
  })

  it('leaves out places, and says that scores wait for a recommendation', () => {
    const html = shortlist(aShortlist({ items: [aStanding({ rank: null })], ranks_shown: false, awaiting_my_review: 1 }))
    expect(html).toContain('One application is waiting for your recommendation')
    expect(html).toContain('Places are left out')
    expect(html).not.toMatch(/tabular-nums">\d+\.</)
  })
})

describe('a request to look again', () => {
  it('says that what an erased person asked about was removed', () => {
    expect(render(<ContestCard contest={aContest({ details_removed: true, reasons: [] })} />)).toContain('was removed with this person’s data')
  })

  it('can be answered once', () => {
    expect(render(<ContestCard contest={aContest()} />)).toContain('Send answer')
    const answered = render(<ContestCard contest={aContest({ state: 'upheld', resolution_note: 'The record is right.' })} />)
    expect(answered).toContain('Answer: The record is right.')
    expect(answered).not.toContain('Send answer')
  })

  const own = (summary: ReturnType<typeof aResult>, isPreview = false) =>
    render(<Eligibility access={{ graduateId: 'graduate-1', isPreview }} applicationId="application-1" summary={summary} />)

  it('is offered with a result, in words that name no rule or score', () => {
    const html = own(aResult())
    expect(html).toContain('Conditions not met')
    expect(html).toContain('Send request')
    expect(html).not.toMatch(/score|rank|points|beneficiary\./i)
  })

  it('says when the reasons were removed', () => {
    expect(own(aResult({ details_removed: true, reasons: [], can_contest: false }))).toContain('were removed with your personal data')
  })

  it('is not offered twice, to a previewer, or without a result', () => {
    const contest = { state: 'open' as const, submitted_at: '2026-03-02T08:00:00Z', due_on: '2026-04-01', resolution_note: '' }
    expect(own(aResult({ can_contest: false, contest }))).toMatch(/An answer is due by/)
    for (const html of [own(aResult({ can_contest: false, contest })), own(aResult(), true), own(aResult({ outcome: null, evaluation_id: null }))]) {
      expect(html).not.toContain('Send request')
    }
  })
})

describe('changes to rules', () => {
  it('name the version they were made against', async () => {
    const save = vi.spyOn(rubricsApi, 'saveDraft').mockResolvedValue({ ...aRubric(), version: 3 })
    const create = vi.spyOn(rubricsApi, 'createDraft').mockResolvedValue(aRubric())
    const { saveDraft } = hookOnce(() => useRulesWrite(aCycle()))
    saveDraft({ version: 2 }, someRules(), '', () => undefined)
    await settled()
    expect(save).toHaveBeenCalledWith(CYCLE, someRules(), { key: expect.any(String) as string, version: 2 })
    saveDraft(null, someRules(), 'DPIA-2026-01', () => undefined)
    await settled()
    expect(create).toHaveBeenCalledWith(CYCLE, { ...someRules(), dpia_reference_code: 'DPIA-2026-01' }, { key: expect.any(String) as string })
  })
})

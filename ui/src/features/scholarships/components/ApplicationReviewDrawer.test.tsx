import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { NotFoundError } from '@/lib/storeTypes'
import { stubMemoryStorage } from '@/lib/testStorage'
import { scholarshipKeys } from '../api/keys'
import type { ApplicationDetail, AwardDetail } from '../api/types'
import { NOT_OPEN_MESSAGE } from '../model/errors'
import { POLICY_HOLD, REVIEWED_IT } from '../model/viewModels'
import { aCase, anAward, aReview } from '../testCases'
import { ApplicationCase, LoadedCase } from './ApplicationReviewDrawer'

const APPROVER = 'user-approver'

function render(detail: ApplicationDetail, over: { userId?: string; award?: AwardDetail; eligible?: { user_id: string; name: string }[] } = {}) {
  return renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <ApplicationCase
        detail={detail}
        userId={over.userId ?? APPROVER}
        eligible={over.eligible}
        decisions={[]}
        award={over.award}
        onLeft={() => undefined}
      />
    </QueryClientProvider>,
  )
}

const buttonNamed = (html: string, label: string) => [...html.matchAll(/<button([^>]*)>([^<]*)<\/button>/g)].filter(([, , text]) => text === label)
const isOffered = (html: string, label: string) => buttonNamed(html, label).some(([, attributes]) => !attributes.includes('disabled=""'))

beforeEach(() => {
  stubMemoryStorage()
})
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('the whole case', () => {
  it('shows the checklist, reviewers, recommendations and history an approver needs', () => {
    const html = render(aCase())
    for (const text of ['Fee statement', 'File 12', 'Rehema Test', 'Strong grades and a clear plan.', 'Application started.', 'BSc Nursing']) {
      expect(html).toContain(text)
    }
  })

  it('shows a declared conflict and marks a recommendation that no longer counts', () => {
    const base = aCase()
    const html = render(
      aCase({
        state: 'UNDER_REVIEW',
        assignments: [{ ...base.assignments[0], state: 'CONFLICT_DECLARED', conflict_reason: 'Shared household' }],
        reviews: [aReview({ is_current: false })],
      }),
    )
    expect(html).toContain('Conflict declared')
    expect(html).toContain('Shared household')
    expect(html).toContain('no longer counts towards a decision')
  })

  it('tells a reviewer why colleagues’ recommendations are missing', () => {
    const html = render(aCase({ state: 'UNDER_REVIEW', reviews: [] }, { can_decide: false, can_recommend: true, assignment_id: 'assignment-1', assignment_version: 1 }))
    expect(html).toContain('hidden until you have made your own')
    expect(isOffered(html, 'Save recommendation')).toBe(true)
  })

  it('shows written text as text', () => {
    const html = render(aCase({ reviews: [aReview({ rationale: '<img src=x onerror=alert(1)>' })] }))
    expect(html).not.toContain('<img')
    expect(html).toContain('&lt;img')
  })
})

describe('when the latest details cannot be read', () => {
  function reloaded(error: Error) {
    const client = new QueryClient()
    const queryKey = scholarshipKeys.detail('application-1')
    client.setQueryData(queryKey, aCase())
    client.getQueryCache().find({ queryKey })?.setState({ status: 'error', error })
    return renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <LoadedCase id="application-1" onLeft={() => undefined} />
      </QueryClientProvider>,
    )
  }

  it('hides a case that is no longer open to this person', () => {
    const html = reloaded(new NotFoundError())
    expect(html).toContain(NOT_OPEN_MESSAGE)
    expect(html).not.toContain('Strong grades')
  })

  it('keeps the case after any other failure, and says it may be out of date', () => {
    const html = reloaded(new Error('offline'))
    expect(html).toContain('may be out of date')
    expect(html).toContain('Strong grades')
  })
})

describe('recording a decision', () => {
  it('follows the server’s switch', () => {
    const open = render(aCase())
    expect(isOffered(open, 'Record decision')).toBe(true)
    expect(open).not.toContain(POLICY_HOLD)
    const held = render(aCase({ decisions_enabled: false }))
    expect(isOffered(held, 'Record decision')).toBe(false)
    expect(held).toContain(POLICY_HOLD)
  })

  it('marks a recommendation made once its author could read a score', () => {
    const words = 'could already read a score'
    expect(render(aCase())).not.toContain(words)
    expect(render(aCase({ reviews: [aReview({ may_follow_a_score: true })] }))).toContain(words)
  })

  it('waits for an open question, told to staff who cannot decide either', () => {
    const waiting = render(aCase({ open_question: 'waiting' }))
    expect(waiting).toContain('must be settled before a decision')
    expect(isOffered(waiting, 'Record decision')).toBe(false)
    expect(render(aCase({ open_question: 'nobody_can_settle' }, { can_decide: false }))).toContain('Nobody can settle it now')
  })

  it('leaves the supporting recommendation to the approver when there are several', () => {
    const html = render(aCase({ reviews: [aReview(), aReview({ id: 'review-2', reviewer_name: 'Baraka Test' })] }))
    expect(html).toContain('Choose a recommendation')
  })

  it('is refused, with the reason, to someone who reviewed the case', () => {
    const html = render(aCase({}, { reviewed_this_case: true }))
    expect(html).toContain(REVIEWED_IT)
    expect(isOffered(html, 'Record decision')).toBe(false)
  })
})

describe('reviewers', () => {
  const eligible = [{ user_id: 'user-free', name: 'Baraka Test' }]

  it('lets a manager remove reviewers, and add one while the server names someone eligible', () => {
    const html = render(aCase({}, { can_manage: true }), { eligible })
    expect(html).toContain('aria-label="Assign a reviewer"')
    expect(html).toContain('aria-label="Remove: Rehema Test"')
    const nobody = render(aCase({}, { can_manage: true }), { eligible: [] })
    expect(nobody).not.toContain('aria-label="Assign a reviewer"')
    expect(nobody).toContain('Nobody else with review authority')
  })

  it('never offers a manager their own removal, and always a way to step away', () => {
    const html = render(aCase({}, { can_manage: true }), { eligible, userId: 'user-reviewer' })
    expect(html).not.toContain('aria-label="Remove: Rehema Test"')
    expect(isOffered(html, 'Declare a conflict and step away')).toBe(true)
  })
})

describe('withdrawing', () => {
  it('is offered to a manager until a decision', () => {
    expect(isOffered(render(aCase({}, { can_manage: true })), 'Withdraw application')).toBe(true)
    expect(buttonNamed(render(aCase({ state: 'APPROVED' }, { can_manage: true })), 'Withdraw application')).toEqual([])
  })
})

describe('the award', () => {
  const withAward = (award: AwardDetail, change: Partial<ApplicationDetail> = {}) =>
    render(aCase({ state: 'APPROVED', award: { id: award.id, state: award.state, version: award.version }, ...change }, { can_manage: true }), { award })

  it('offers only legal steps', () => {
    const active = withAward(anAward())
    expect(isOffered(active, 'Put on hold')).toBe(true)
    expect(isOffered(active, 'Complete')).toBe(true)
    expect(buttonNamed(active, 'Activate')).toEqual([])
    expect(buttonNamed(active, 'Resume')).toEqual([])
    const ended = withAward(anAward({ state: 'CANCELLED' }))
    for (const label of ['Activate', 'Put on hold', 'Resume', 'Complete', 'Cancel award']) expect(buttonNamed(ended, label)).toEqual([])
  })

  it('keeps activation shut until the dates and conditions are there', () => {
    const html = withAward(anAward({ state: 'PENDING_ACTIVATION', activated_at: null, starts_on: null }))
    expect(isOffered(html, 'Activate')).toBe(false)
    expect(html).toContain('Add a start date before activating this award.')
  })

  it('explains a hold that only a new decision can release', () => {
    const html = withAward(anAward({ state: 'ON_HOLD', hold_kind: 'RECONSIDERATION' }), { state: 'UNDER_REVIEW' })
    expect(html).toContain('on hold while the decision is reconsidered')
    expect(buttonNamed(html, 'Resume')).toEqual([])
  })

  it('shows its amount, dates and history', () => {
    const html = withAward(anAward())
    for (const text of ['KES 45,000.50', 'Keep passing grades.', 'Approved by the panel']) expect(html).toContain(text)
  })
})

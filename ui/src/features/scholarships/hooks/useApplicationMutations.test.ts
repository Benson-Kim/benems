import { createElement } from 'react'
import { QueryClient } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { authApi } from '@/lib/authApi'
import { ConflictError } from '@/lib/storeTypes'
import { stubMemoryStorage } from '@/lib/testStorage'
import { scholarshipKeys } from '../api/keys'
import { staffApi } from '../api/staffApi'
import type { ApplicationDetail, StaffApi } from '../api/types'
import { STALE_MESSAGE } from '../model/errors'
import { aCase, anAward } from '../testCases'
import { hookOnce, settled } from '../testHooks'
import { PanelActivityContext, type PanelActivity } from './panelActivity'
import { useApplicationMutations } from './useApplicationMutations'

const detail = aCase({ version: 7, current_revision: 3 })
const award = anAward({ version: 5 })
const terms = { starts_on: null, ends_on: null, amount_minor: null, currency: null, conditions: '' }
const receipt = {
  id: detail.id,
  application_id: detail.id,
  application_state: 'UNDER_REVIEW',
  application_version: 8,
  state: 'UNDER_REVIEW',
  version: 8,
  current_revision: 4,
  current_material_revision: 4,
}

const answer = (method: keyof StaffApi, value: unknown = receipt) => vi.spyOn(staffApi, method as 'getSummary').mockResolvedValue(value as never)
const writes = (client?: QueryClient, activity?: PanelActivity) =>
  hookOnce(
    () => useApplicationMutations(detail, 'test'),
    client,
    (children) => (activity ? createElement(PanelActivityContext, { value: activity }, children) : children),
  )
const lastOptions = (spy: ReturnType<typeof answer>) => (spy.mock.calls.at(-1) as unknown[]).at(-1)

beforeEach(() => {
  stubMemoryStorage()
  authApi.clearStepUp()
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('each change names the version of the record it changes', () => {
  type Writes = ReturnType<typeof writes>
  const assignment = { id: 'assignment-1', version: 2 }
  const cases: [string, keyof StaffApi, (w: Writes) => void, number][] = [
    ['a revision', 'reviseApplication', (w) => w.revise({ summary: 'Note', course_label: 'BSc' }, () => undefined), 7],
    ['a step', 'moveApplication', (w) => w.move({ action: 'REQUEST_INFORMATION', reason: 'Fee statement' }, () => undefined), 7],
    ['a reviewer', 'changeAssignment', (w) => w.changeReviewer({ action: 'ASSIGN', reviewer_id: 'user-1' }, () => undefined), 7],
    ['stepping away', 'stepAway', (w) => w.stepAway('Related', () => undefined), 7],
    ['a conflict', 'declareConflict', (w) => w.declareConflictFor(assignment, 'Related', () => undefined), 2],
    ['a recommendation', 'submitReview', (w) => w.recommend(assignment, { recommendation: 'AWARD', rationale: 'Clear need' }, () => undefined), 2],
    ['award terms', 'updateAward', (w) => w.updateAward(award, { conditions: 'New' }, () => undefined), 5],
  ]
  it.each(cases)('%s', async (_name, method, send, version) => {
    const spy = answer(method)
    send(writes())
    await settled()
    expect(lastOptions(spy)).toEqual({ key: expect.any(String) as string, version })
  })

  it('and a recommendation or decision also names the revision that was read', async () => {
    await authApi.verifyStepUp({ kind: 'totp', code: '123456' })
    const review = answer('submitReview')
    const decision = answer('recordDecision')
    const w = writes()
    w.recommend(assignment, { recommendation: 'AWARD', rationale: 'Clear need' }, () => undefined)
    await settled()
    w.decide({ outcome: 'APPROVED', reason: 'Agreed', supporting_review_id: 'review-1' }, () => undefined)
    await settled()
    expect(review.mock.calls[0]).toEqual([
      'assignment-1',
      { recommendation: 'AWARD', rationale: 'Clear need', case_revision: 3, expected_application_version: 7 },
      { key: expect.any(String) as string, version: 2 },
    ])
    expect(decision.mock.calls[0]).toEqual([
      'application-1',
      { outcome: 'APPROVED', reason: 'Agreed', supporting_review_id: 'review-1', case_revision: 3 },
      { key: expect.any(String) as string, version: 7 },
    ])
  })
})

describe('changes that wait for a step-up check', () => {
  type Writes = ReturnType<typeof writes>
  const sensitive: [string, keyof StaffApi, (w: Writes) => void, number][] = [
    ['a decision', 'recordDecision', (w) => w.decide({ outcome: 'DECLINED', reason: 'Agreed', supporting_review_id: 'r' }, () => undefined), 7],
    ['reopening one', 'reconsider', (w) => w.reconsider({ reason: 'New evidence', award_action: 'HOLD' }, () => undefined), 7],
    ['a new award', 'createAward', (w) => w.createAward(terms, 'Approved', () => undefined), 7],
    ['an award step', 'moveAward', (w) => w.moveAward(award, 'ACTIVATE', 'Enrolled', () => undefined), 5],
  ]
  it.each(sensitive)('%s', async (_name, method, send, version) => {
    const spy = answer(method)
    const w = writes()
    send(w)
    await settled()
    expect(spy).not.toHaveBeenCalled()
    await authApi.verifyStepUp({ kind: 'totp', code: '123456' })
    send(w)
    await settled()
    expect(spy).toHaveBeenCalledOnce()
    expect(lastOptions(spy)).toEqual({ key: expect.any(String) as string, version })
  })
})

describe('what is on screen afterwards', () => {
  const loaded = () => {
    const client = new QueryClient()
    client.setQueryData(scholarshipKeys.detail(detail.id), detail)
    client.setQueryData(scholarshipKeys.decisions(detail.id), [])
    return client
  }

  it('shows the saved state and version at once', async () => {
    answer('moveApplication')
    const client = loaded()
    writes(client).move({ action: 'REQUEST_INFORMATION', reason: 'Fee statement' }, () => undefined)
    await settled()
    expect(client.getQueryData<ApplicationDetail>(scholarshipKeys.detail(detail.id))).toMatchObject({ state: 'UNDER_REVIEW', version: 8, current_revision: 4 })
  })

  it('drops everything loaded about a case the person stepped away from', async () => {
    answer('stepAway')
    const client = loaded()
    const onLeft = vi.fn()
    writes(client).stepAway('Related', onLeft)
    await settled()
    expect(onLeft).toHaveBeenCalledOnce()
    expect(client.getQueriesData({ queryKey: scholarshipKeys.case(detail.id) })).toEqual([])
  })

  it('reads the case again after a conflict and tells the panel nothing was saved', async () => {
    vi.spyOn(staffApi, 'moveApplication').mockRejectedValue(new ConflictError(null))
    const client = loaded()
    const notify = vi.fn()
    const onSaved = vi.fn()
    writes(client, { track: (work) => work, notify, setUnsaved: () => undefined }).move({ action: 'WITHDRAW', reason: 'Asked to' }, onSaved)
    await settled()
    expect(onSaved).not.toHaveBeenCalled()
    expect(notify.mock.calls).toEqual([[null], [STALE_MESSAGE]])
    expect(client.getQueryState(scholarshipKeys.detail(detail.id))?.isInvalidated).toBe(true)
  })

  it('lets the panel follow a save until the server answers', async () => {
    let finish: (value: unknown) => void = () => undefined
    vi.spyOn(staffApi, 'moveApplication').mockReturnValue(new Promise((resolve) => (finish = resolve as typeof finish)))
    const running: boolean[] = []
    const track: PanelActivity['track'] = async (work) => {
      running.push(true)
      const saved = await work
      running.push(false)
      return saved
    }
    writes(undefined, { track, notify: () => undefined, setUnsaved: () => undefined }).move({ action: 'WITHDRAW', reason: 'Asked to' }, () => undefined)
    await settled()
    expect(running).toEqual([true])
    finish(receipt)
    await settled()
    expect(running).toEqual([true, false])
  })
})

import { describe, expect, it } from 'vitest'
import { aLine, anAllocation, aRecord } from '../testRecords'
import { allocationInput, allocationValues, lineInput, lineValues, recordInput, recordValues } from './drafts'
import { allocationProblem, depositProblem, lineProblem, poolProblem, reasonProblem, recordProblem, refundProblem, withdrawalProblem } from './validation'

const TODAY = '2026-11-10'
const line = lineInput(lineValues(aLine()))
const record = recordInput(recordValues(aRecord()))
const allocation = allocationInput(allocationValues(anAllocation()))

describe('what the forms refuse', () => {
  it('nothing, when everything is filled in', () => {
    expect(lineProblem(line)).toBeNull()
    expect(recordProblem(record, aLine(), TODAY)).toBeNull()
    expect(allocationProblem(allocation)).toBeNull()
    expect(poolProblem({ code: 'GENERAL', name: 'General', currency: 'KES' })).toBeNull()
  })

  it.each([0, -1, 1.5, Number.MAX_SAFE_INTEGER + 1])('an amount of %s', (amount_minor) => {
    expect(depositProblem({ amount_minor, reference: '' })).toMatch(/above zero/)
    expect(withdrawalProblem({ amount_minor, purpose: 'Rent', reference: '' })).toMatch(/above zero/)
    expect(recordProblem({ ...record, amount_minor }, null, TODAY)).toMatch(/above zero/)
  })

  it('a payment dated tomorrow, but not today', () => {
    expect(recordProblem({ ...record, occurred_on: TODAY }, null, TODAY)).toBeNull()
    expect(recordProblem({ ...record, occurred_on: '2026-11-11' }, null, TODAY)).toBe('Payment date cannot be in the future.')
    expect(recordProblem({ ...record, occurred_on: '2026-02-30' }, null, TODAY)).toBe('Enter a valid payment date.')
  })

  it('a record that does not fit its line', () => {
    expect(recordProblem({ ...record, currency: 'USD' }, aLine(), TODAY)).toMatch(/in KES/)
    expect(recordProblem({ ...record, kind: 'INCOME' }, aLine(), TODAY)).toBe('Only expenses are charged to a budget line.')
  })

  it('an allocation to nobody, or to an uncounted group', () => {
    const to = allocation.recipient
    expect(allocationProblem({ ...allocation, recipient: { ...to, beneficiary_id: null } })).toMatch(/college student/)
    expect(allocationProblem({ ...allocation, recipient: { ...to, kind: 'SCHOOL', beneficiary_id: null, school_id: 's1' } })).toMatch(/how many people/)
    expect(allocationProblem({ ...allocation, recipient: { ...to, kind: 'NEED', beneficiary_id: null, need_label: ' ', recipient_count: 3 } })).toMatch(/Name the need/)
  })

  it('a refund of nothing, or of more than is left of its payment', () => {
    const problem = (amount_minor: number) => refundProblem({ amount_minor, reference: '' }, 500)
    expect(problem(0)).toMatch(/above zero/)
    expect(problem(501)).toMatch(/more than what is left/)
    expect(problem(500)).toBeNull()
  })

  it('a reason too short to mean anything', () => {
    expect(reasonProblem(' ok ')).toMatch(/at least 3/)
    expect(reasonProblem('x'.repeat(301))).toMatch(/300 characters/)
    expect(reasonProblem('Entered twice')).toBeNull()
  })
})

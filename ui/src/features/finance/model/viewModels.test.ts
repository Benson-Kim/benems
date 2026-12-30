import { describe, expect, it } from 'vitest'
import { amani, anAllocation, aWithdrawal, baraka, chebet } from '../testRecords'
import { allocationView, confirmPayWithdrawal, recipientDetail, withdrawalView } from './viewModels'

const at = '2026-11-03T10:00:00Z'

describe('three people on an allocation', () => {
  const approved = anAllocation({ status: 'APPROVED', approval: { by: baraka, at } })

  it('the drafter cannot approve', () => {
    expect(allocationView(anAllocation(), amani.id).ownPart).toMatch(/someone else approves/)
    expect(allocationView(anAllocation(), baraka.id).ownPart).toBeNull()
  })

  it('neither the drafter nor the approver can pay', () => {
    expect(allocationView(approved, amani.id).ownPart).toMatch(/someone else pays/)
    expect(allocationView(approved, baraka.id.toUpperCase()).ownPart).toMatch(/someone else pays/)
    expect(allocationView(approved, chebet.id).ownPart).toBeNull()
  })

  it('nobody has a step left once it is paid', () => {
    const paid = anAllocation({ status: 'DISBURSED', approval: { by: baraka, at }, payment: { by: chebet, at, reference: 'TT-9' } })
    expect(allocationView(paid, amani.id)).toMatchObject({ detail: expect.stringMatching(/Paid by Chebet Test.*reference TT-9/) as string, ownPart: null })
  })
})

describe('three people on a withdrawal', () => {
  const steps = (w: ReturnType<typeof aWithdrawal>, id: string) => {
    const { canApprove, canReject, canPay } = withdrawalView(w, id)
    return [canApprove && 'approve', canReject && 'reject', canPay && 'pay'].filter(Boolean)
  }
  const approved = aWithdrawal({ status: 'APPROVED', decided_by: baraka, decided_at: at })

  it.each([
    ['whoever asked, while it waits', aWithdrawal(), amani.id, []],
    ['someone else, while it waits', aWithdrawal(), baraka.id, ['approve', 'reject']],
    ['whoever asked, once approved', approved, amani.id, []],
    ['the approver, once approved', approved, baraka.id, ['reject']],
    ['a third person, once approved', approved, chebet.id, ['reject', 'pay']],
    ['anyone, once rejected', aWithdrawal({ status: 'REJECTED', decided_by: baraka, decided_at: at }), chebet.id, []],
    ['anyone, once paid', aWithdrawal({ status: 'EXECUTED', decided_by: baraka, decided_at: at, executed_by: chebet, executed_at: at }), chebet.id, []],
  ])('%s', (_who, w, id, expected) => {
    expect(steps(w, id)).toEqual(expected)
  })

  it('is told that paying out cannot be undone', () => {
    expect(confirmPayWithdrawal(approved)).toMatchObject({ permanent: true, consequence: expect.stringContaining('cannot be undone') as string })
  })
})

it('dates a step by the day in Nairobi, not by the server’s clock', () => {
  expect(withdrawalView(aWithdrawal({ requested_at: '2026-12-24T22:58:00Z' }), chebet.id).detail).toBe('Asked for by Amani Test, 25 Dec 2026')
})

it('never names a child at a school, only how many there are', () => {
  const { recipient } = anAllocation()
  expect(recipientDetail(anAllocation({ recipient: { ...recipient, kind: 'SCHOOL', recipient_count: 1 } }))).toBe('1 student')
  expect(recipientDetail(anAllocation({ recipient: { ...recipient, merged_into_id: 'student-9' } }))).toBe('KH-0001, record since merged')
  expect(recipientDetail(anAllocation({ recipient: { ...recipient, name: 'KH-0001', is_name_withheld: true } }))).toBe('Schoolchild, shown by code')
})

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { authApi } from '@/lib/authApi'
import { StepUpRequiredError } from '@/lib/errors'
import { archiveEvent, deleteEvent } from '@/lib/events'
import { eventStore } from '@/lib/eventStore'
import type { DutyScope } from '@/lib/missionTypes'
import { signInSession, signOutSession } from '@/lib/session'
import { resetMockData } from '@/lib/mockStore'
import { ConflictError, NotFoundError } from '@/lib/storeTypes'
import { stubMemoryStorage } from '@/lib/testStorage'
import { demoFinanceApi as api } from './demoAdapter'

const org: DutyScope[] = [{ kind: 'ORGANIZATION' }]
const oneEvent = (eventId: string): DutyScope[] => [{ kind: 'EVENT', eventId }]

async function signIn(memberId: string, role = 'System Admin', scope = org) {
  signInSession({ memberId, name: `Person ${memberId}`, initials: 'PT', role, scope })
  await authApi.verifyStepUp({ kind: 'totp', code: '123456' })
}

let keys = 0
const write = () => ({ key: `k${(keys += 1)}` })
const on = ({ version }: { version: number }) => ({ ...write(), version })

const pool = async (id = 'FP-001') => {
  const found = (await api.listPools(false, null)).items.find((p) => p.id === id)
  if (!found) throw new Error(`${id} is not listed`)
  return found
}
const allocation = async (id: string) => {
  const found = (await api.listAllocations('MT-2027', false)).items.find((a) => a.id === id)
  if (!found) throw new Error(`${id} is not listed`)
  return found
}
const sumOfMovements = async (id: string) => (await api.listMovements(id, null)).items.reduce((sum, m) => sum + m.delta_minor, 0)

beforeEach(async () => {
  stubMemoryStorage()
  await signIn('P1')
  resetMockData()
})
afterEach(() => {
  signOutSession()
  authApi.clearStepUp()
  vi.unstubAllGlobals()
})

describe('a pool', () => {
  it('always holds exactly what its ledger adds up to', async () => {
    await signIn('P1')
    await api.deposit('FP-001', { amount_minor: 700, reference: 'Gift' }, write())
    const { balance_minor } = await pool()
    expect(balance_minor).toBe(25000700)
    expect(await sumOfMovements('FP-001')).toBe(balance_minor)
  })

  it('takes a repeated deposit once', async () => {
    await signIn('P1')
    const again = write()
    await api.deposit('FP-001', { amount_minor: 700, reference: '' }, again)
    await api.deposit('FP-001', { amount_minor: 700, reference: '' }, again)
    expect((await pool()).balance_minor).toBe(25000700)
  })

  it('needs the permission, then the second factor', async () => {
    await signIn('P1', 'Mission coordinator')
    await expect(api.listPools(false, null)).rejects.toThrow(/see fund pools/)
    await signIn('P1')
    authApi.clearStepUp()
    await expect(api.deposit('FP-001', { amount_minor: 1, reference: '' }, write())).rejects.toBeInstanceOf(StepUpRequiredError)
  })

  it('is not archived while it holds money', async () => {
    await signIn('P1')
    await expect(api.archivePool('FP-002', 'No longer used', on(await pool('FP-002')))).rejects.toThrow(/still holds money/)
    const empty = await api.createPool({ code: 'spare', name: 'Spare', currency: 'KES' }, write())
    expect(empty).toMatchObject({ code: 'SPARE', balance_minor: 0 })
    await expect(api.createPool({ code: 'Spare ', name: 'Other', currency: 'KES' }, write())).rejects.toThrow(/already has this code/)
    await expect(api.archivePool(empty.id, 'No longer used', on(empty))).resolves.toMatchObject({ archive_reason: 'No longer used' })
  })
})

describe('a withdrawal', () => {
  const ask = () => api.requestWithdrawal('FP-001', { amount_minor: 500, purpose: 'Rent', reference: '' }, write())

  it('takes three people, and moves money only at the end', async () => {
    await signIn('P1')
    const asked = await ask()
    await expect(api.approveWithdrawal(asked.id, '', on(asked))).rejects.toThrow(/Separation of duties/)
    await signIn('P2')
    const approved = await api.approveWithdrawal(asked.id, 'Agreed', on(asked))
    expect((await pool()).balance_minor).toBe(25000000)
    await expect(api.executeWithdrawal(asked.id, on(approved))).rejects.toThrow(/Separation of duties/)
    await signIn('P1')
    await expect(api.executeWithdrawal(asked.id, on(approved))).rejects.toThrow(/Separation of duties/)
    await signIn('P3')
    await expect(api.executeWithdrawal(asked.id, on(approved))).resolves.toMatchObject({ status: 'EXECUTED', executed_by: { id: 'P3' } })
    expect((await pool()).balance_minor).toBe(24999500)
    expect(await sumOfMovements('FP-001')).toBe(24999500)
  })

  it('cannot take more than the pool holds, or be paid after a rejection', async () => {
    await signIn('P1')
    const large = await api.requestWithdrawal('FP-001', { amount_minor: 25000001, purpose: 'Too much', reference: '' }, write())
    await signIn('P2')
    const approved = await api.approveWithdrawal(large.id, '', on(large))
    await signIn('P3')
    await expect(api.executeWithdrawal(large.id, on(approved))).rejects.toThrow(/does not hold enough/)
    const rejected = await api.rejectWithdrawal(large.id, 'Not affordable', on(approved))
    await expect(api.executeWithdrawal(large.id, on(rejected))).rejects.toThrow(/cannot take that step/)
  })
})

describe('an allocation', () => {
  const pay = { fund_pool_id: 'FP-001', reference: 'TT-9' }

  it('is paid by a third person, once, out of a pool', async () => {
    await signIn('P3')
    const approved = await allocation('AL-001')
    const paid = await api.disburseAllocation('AL-001', pay, on(approved))
    expect(paid).toMatchObject({ status: 'DISBURSED', payment: { by: { id: 'P3' }, reference: 'TT-9' } })
    expect((await pool()).balance_minor).toBe(20500000)
    await expect(api.disburseAllocation('AL-001', pay, on(paid))).rejects.toThrow(/has been paid/)
    await expect(api.archiveAllocation('AL-001', 'Entered twice', on(paid))).rejects.toThrow(/has been paid/)
    expect((await pool()).balance_minor).toBe(20500000)
  })

  it('gives money back to its pool once a second person confirms it, up to what was paid', async () => {
    await signIn('P3')
    await api.disburseAllocation('AL-001', pay, on(await allocation('AL-001')))
    const [payment] = (await api.listMovements('FP-001', null)).items
    expect(payment).toMatchObject({ kind: 'POOL_ALLOCATION_DEBIT', refundable_minor: 4500000, refunds_id: null })
    const back = (amount_minor: number, poolId = 'FP-001') => api.recordRefund(poolId, payment.id, { amount_minor, reference: 'RF-1' }, write())
    await expect(back(4500001)).rejects.toThrow(/more than what is left/)
    await expect(back(1, 'FP-002')).rejects.toBeInstanceOf(NotFoundError)
    const waiting = await back(1500000)
    expect(waiting).toMatchObject({ status: 'WAITING', payment_id: payment.id, paid_minor: 4500000, recorded_by: { id: 'P3' } })
    expect((await pool()).balance_minor).toBe(20500000)
    await expect(back(3000001)).rejects.toThrow(/more than what is left/)
    await expect(api.confirmRefund(waiting.id, on(waiting))).rejects.toThrow(/Separation of duties/)
    await signIn('P2')
    const confirmed = await api.confirmRefund(waiting.id, on(waiting))
    expect(confirmed).toMatchObject({ status: 'CONFIRMED', confirmed_by: { id: 'P2' } })
    expect((await pool()).balance_minor).toBe(22000000)
    await expect(api.rejectRefund(waiting.id, 'Not on the statement', on(confirmed))).rejects.toThrow(/cannot take that step/)
    const [refund, paid] = (await api.listMovements('FP-001', null)).items
    expect(refund).toMatchObject({ kind: 'POOL_REFUND', refunds_id: payment.id, refundable_minor: 0, delta_minor: 1500000 })
    expect(paid.refundable_minor).toBe(3000000)
    expect(await allocation('AL-001')).toMatchObject({ status: 'DISBURSED', amount_minor: 4500000, refunded_minor: 1500000 })
    await expect(api.recordRefund('FP-001', refund.id, { amount_minor: 1, reference: '' }, write())).rejects.toThrow(/Only a paid/)
    expect(await sumOfMovements('FP-001')).toBe((await pool()).balance_minor)
    const mistaken = await back(3000000)
    const turnedDown = await api.rejectRefund(mistaken.id, 'Not on the statement', on(mistaken))
    expect(turnedDown).toMatchObject({ status: 'REJECTED', rejection_reason: 'Not on the statement', movement_id: null })
    expect((await api.listRefunds('FP-001', null)).items.map((r) => r.status)).toEqual(['REJECTED', 'CONFIRMED'])
    await expect(back(3000000)).resolves.toMatchObject({ status: 'WAITING' })
  })

  it('takes nothing from a pool of another currency, or before it is approved', async () => {
    await signIn('P3')
    await expect(api.disburseAllocation('AL-001', { ...pay, fund_pool_id: 'FP-002' }, on(await allocation('AL-001')))).rejects.toThrow(/holds USD/)
    await expect(api.disburseAllocation('AL-003', { ...pay, fund_pool_id: 'FP-002' }, on(await allocation('AL-003')))).rejects.toThrow(/needs an approval/)
    expect((await pool('FP-002')).balance_minor).toBe(500000)
  })

  it('is refused to whoever approved it', async () => {
    await signIn('P2')
    const approved = await api.approveAllocation('AL-003', on(await allocation('AL-003')))
    await expect(api.disburseAllocation('AL-003', { ...pay, fund_pool_id: 'FP-002' }, on(approved))).rejects.toThrow(/someone else must pay/)
  })

  it('asks for the description again when the recipient changes', async () => {
    await signIn('P1')
    const draft = await allocation('AL-003')
    const recipient = { kind: 'NEED' as const, beneficiary_id: null, school_id: null, need_label: 'Books', recipient_count: 3 }
    await expect(api.updateAllocation('AL-003', { recipient }, on(draft))).rejects.toThrow(/Describe what this pays for again/)
    await expect(api.updateAllocation('AL-003', { recipient, description: 'Set books' }, on(draft))).resolves.toMatchObject({ recipient: { name: 'Books' } })
  })

  it('keeps the event it was paid on', async () => {
    await signIn('P3')
    await api.disburseAllocation('AL-001', pay, on(await allocation('AL-001')))
    const event = eventStore.get('MT-2027')
    if (!event) throw new Error('MT-2027 is missing from the seed')
    const archived = await archiveEvent(event.id, event.version, 'Finished')
    await expect(deleteEvent(archived.id, archived.version)).rejects.toThrow(/Money was paid out/)
    expect((await api.listLines('MT-2027', false)).items.length).toBeGreaterThan(0)
  })
})

describe('another event’s money', () => {
  it('is not listed, and looks missing whatever version is named', async () => {
    await signIn('P1', 'Event coordinator', oneEvent('EV-HAR-2027'))
    await expect(api.listRecords('MT-2027', false)).rejects.toThrow()
    await expect(api.archiveRecord('FR-003', 'Not mine', { key: 'a', version: 1 })).rejects.toBeInstanceOf(NotFoundError)
    await expect(api.archiveRecord('FR-003', 'Not mine', { key: 'b', version: 9 })).rejects.toBeInstanceOf(NotFoundError)
    await expect(api.archiveRecord('FR-001', 'Mine', { key: 'c', version: 9 })).rejects.toBeInstanceOf(ConflictError)
  })
})

describe('a receipt', () => {
  const file = new File(['%PDF'], 'r.pdf')
  const checked = async (eventId: string) => {
    const { id } = await api.addReceipt(eventId, 'r.pdf', write())
    await api.sendReceipt(id, file)
    await api.getReceipt(id)
    return id
  }

  it('belongs to one record of its own event', async () => {
    await signIn('P1')
    const id = await checked('EV-HAR-2027')
    await expect(api.updateRecord('FR-001', { receipt_document_id: id }, { ...write(), version: 1 })).resolves.toMatchObject({ receipt_document_id: id })
    await expect(api.updateRecord('FR-002', { receipt_document_id: id }, { ...write(), version: 1 })).rejects.toThrow(/already belongs to another record/)
    await expect(api.updateRecord('FR-003', { receipt_document_id: id }, { ...write(), version: 1 })).rejects.toThrow(/from this event/)
  })

  it('is not attached before it has been checked', async () => {
    await signIn('P1')
    const { id } = await api.addReceipt('EV-HAR-2027', 'r.pdf', write())
    await expect(api.updateRecord('FR-001', { receipt_document_id: id }, { ...write(), version: 1 })).rejects.toThrow(/checked receipt/)
  })
})

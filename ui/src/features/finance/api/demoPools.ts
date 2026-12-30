import { isServerApiMode } from '@/lib/apiMode'
import { organizationContext } from '@/lib/authContext'
import { createMockStore, type Draft, type StoredRecord } from '@/lib/mockStore'
import type { MissionAllocation } from '@/lib/missionAllocations'
import { sequence } from '@/lib/eventBudgets'
import { assertAllowed, type Action } from '@/lib/permissions'
import { signedInUser } from '@/lib/session'
import type { WithdrawalStatus } from '../model/enums'
import { depositProblem, poolProblem, reasonProblem, refundProblem, withdrawalProblem } from '../model/validation'
import { archiveOf, check, once, opened, refuse, requireStepUp, signedInPerson } from './demoRules'
import type { CursorPage, FinanceApi, FundPool, PersonRef, PoolMovement, PoolRefund, PoolWithdrawal } from './types'

type StoredPool = StoredRecord & Pick<FundPool, 'code' | 'name' | 'currency' | 'balance_minor'>
type StoredWithdrawal = StoredRecord & Omit<PoolWithdrawal, 'id' | 'version'>
type StoredMovement = StoredRecord & Omit<PoolMovement, 'id' | 'fx_transfer_id' | 'cost_basis' | 'refunds_id' | 'refundable_minor'> & { fund_pool_id: string; refunds_id?: string }

type StoredRefund = StoredRecord & Omit<PoolRefund, 'id' | 'version' | 'payment_kind' | 'paid_minor' | 'paid_at' | 'currency'>

const PAGE_SIZE = 25
const fresh = { version: 1, archivedAt: null } as const
const esther: PersonRef = { id: 'demo-esther', name: 'Esther Mwangi' }
const daniel: PersonRef = { id: 'demo-daniel', name: 'Daniel Otieno' }

const deposited = (id: string, fund_pool_id: string, currency: FundPool['currency'], delta_minor: number): StoredMovement => ({
  ...fresh,
  id,
  fund_pool_id,
  transfer_group_id: id,
  kind: 'POOL_DEPOSIT',
  currency,
  delta_minor,
  reference: 'Opening deposit',
  allocation_id: null,
  withdrawal_id: null,
  recorded_by: esther,
  recorded_at: '2026-10-01T08:00:00Z',
})

const asked = (id: string, requested_by: PersonRef, amount_minor: number, purpose: string): StoredWithdrawal => ({
  ...fresh,
  id,
  fund_pool_id: 'FP-001',
  currency: 'KES',
  amount_minor,
  purpose,
  reference: '',
  status: 'PENDING',
  requested_by,
  requested_at: '2026-11-02T09:00:00Z',
  decided_by: null,
  decided_at: null,
  decision_note: '',
  executed_by: null,
  executed_at: null,
})

export const demoPoolStore = createMockStore<StoredPool>({
  key: 'fundPools',
  revision: 1,
  nextId: sequence('FP'),
  apiStore: null,
  seed: [
    { ...fresh, id: 'FP-001', code: 'GENERAL', name: 'General fund', currency: 'KES', balance_minor: 25000000 },
    { ...fresh, id: 'FP-002', code: 'MISSION-USD', name: 'Mission trips, US gifts', currency: 'USD', balance_minor: 500000 },
  ],
})

const withdrawalStore = createMockStore<StoredWithdrawal>({
  key: 'fundPoolWithdrawals',
  revision: 1,
  nextId: sequence('PW'),
  apiStore: null,
  seed: [
    asked('PW-001', esther, 150000, 'Bank charges for October'),
    {
      ...asked('PW-002', daniel, 1200000, 'Office rent for November'),
      status: 'APPROVED',
      decided_by: esther,
      decided_at: '2026-11-03T09:00:00Z',
    },
  ],
})

const movementStore = createMockStore<StoredMovement>({
  key: 'fundMovements',
  revision: 1,
  nextId: sequence('FM'),
  apiStore: null,
  seed: [deposited('FM-001', 'FP-001', 'KES', 25000000), deposited('FM-002', 'FP-002', 'USD', 500000)],
})

const refundStore = createMockStore<StoredRefund>({ key: 'fundPoolRefunds', revision: 1, nextId: sequence('RF'), apiStore: null, seed: [] })

// Without a listener this tab would check a change against its own old copy and save over another tab's.
if (!isServerApiMode) for (const store of [demoPoolStore, withdrawalStore, movementStore, refundStore]) store.subscribe(() => undefined)

const toPool = (p: StoredPool): FundPool => ({ ...archiveOf(p), code: p.code, name: p.name, currency: p.currency, balance_minor: p.balance_minor })

const toWithdrawal = (w: StoredWithdrawal): PoolWithdrawal => ({
  id: w.id,
  version: w.version,
  fund_pool_id: w.fund_pool_id,
  currency: w.currency,
  amount_minor: w.amount_minor,
  purpose: w.purpose,
  reference: w.reference,
  status: w.status,
  requested_by: w.requested_by,
  requested_at: w.requested_at,
  decided_by: w.decided_by,
  decided_at: w.decided_at,
  decision_note: w.decision_note,
  executed_by: w.executed_by,
  executed_at: w.executed_at,
})

const paymentOf = (id: string) => opened(movementStore.get(id), true)

const toRefund = (r: StoredRefund): PoolRefund => {
  const paid = paymentOf(r.payment_id)
  return {
    id: r.id,
    version: r.version,
    fund_pool_id: r.fund_pool_id,
    payment_id: r.payment_id,
    payment_kind: paid.kind,
    paid_minor: -paid.delta_minor,
    paid_at: paid.recorded_at,
    currency: paid.currency,
    amount_minor: r.amount_minor,
    reference: r.reference,
    status: r.status,
    recorded_by: r.recorded_by,
    recorded_at: r.recorded_at,
    confirmed_by: r.confirmed_by,
    confirmed_at: r.confirmed_at,
    movement_id: r.movement_id,
    rejected_by: r.rejected_by,
    rejected_at: r.rejected_at,
    rejection_reason: r.rejection_reason,
  }
}

const sumOf = (rows: readonly StoredMovement[]) => rows.reduce((sum, m) => sum + m.delta_minor, 0)
const isPayment = (m: StoredMovement) => m.kind === 'POOL_WITHDRAWAL' || m.kind === 'POOL_ALLOCATION_DEBIT'
/** A refund that waits takes its share of the payment too, so the same money is not recorded twice. */
const refundableOf = (m: StoredMovement) => {
  if (!isPayment(m)) return 0
  const taken = refundStore.list().filter((r) => r.payment_id === m.id && r.status !== 'REJECTED')
  return taken.reduce((left, r) => left - r.amount_minor, -m.delta_minor)
}

export const refundedOf = (allocationId: string) => sumOf(movementStore.list().filter((m) => m.kind === 'POOL_REFUND' && m.allocation_id === allocationId))

const toMovement = (m: StoredMovement): PoolMovement => ({
  id: m.id,
  transfer_group_id: m.transfer_group_id,
  kind: m.kind,
  currency: m.currency,
  delta_minor: m.delta_minor,
  reference: m.reference,
  allocation_id: m.allocation_id,
  withdrawal_id: m.withdrawal_id,
  fx_transfer_id: null,
  refunds_id: m.refunds_id ?? null,
  refundable_minor: refundableOf(m),
  cost_basis: [],
  recorded_by: m.recorded_by,
  recorded_at: m.recorded_at,
})

function pageOf<T>(rows: readonly T[], cursor: string | null): CursorPage<T> {
  const start = Number(cursor ?? 0)
  const end = start + PAGE_SIZE
  return { items: rows.slice(start, end), next_cursor: end < rows.length ? String(end) : null }
}

const newestFirst = <T>(rows: readonly T[]) => [...rows].reverse()

const allow = (action: Action) => assertAllowed(signedInUser, action, organizationContext())

/** Every change to a pool needs the permission first, then the second factor. */
const change = <T>(action: Action, key: string, work: () => T) =>
  once(key, async () => {
    allow(action)
    requireStepUp()
    return work()
  })

const poolOf = (id: string, version?: number) => opened(demoPoolStore.get(id), true, version)

function activePool(id: string, version?: number) {
  const pool = poolOf(id, version)
  if (pool.archivedAt) refuse('conflict', 'This fund pool is archived. Restore it first.')
  return pool
}

const requireOwnCode = (code: string, ownId = '') => {
  if (demoPoolStore.list().some((p) => p.id !== ownId && p.code === code)) refuse('conflict', 'Another fund pool already has this code.')
}

type Movement = Pick<PoolMovement, 'kind' | 'delta_minor' | 'reference'> & Partial<Pick<StoredMovement, 'allocation_id' | 'withdrawal_id' | 'refunds_id'>>

function move(pool: StoredPool, { allocation_id = null, withdrawal_id = null, ...movement }: Movement) {
  const balance_minor = pool.balance_minor + movement.delta_minor
  if (balance_minor < 0) refuse('insufficient_funds', 'This fund pool does not hold enough for that amount.')
  const saved = demoPoolStore.update(pool.id, pool.version, { balance_minor })
  const entry: Draft<StoredMovement> = {
    ...movement,
    allocation_id,
    withdrawal_id,
    fund_pool_id: pool.id,
    transfer_group_id: `${pool.id}-${saved.version}`,
    currency: pool.currency,
    recorded_by: signedInPerson(),
    recorded_at: new Date().toISOString(),
  }
  return { pool: saved, movement: movementStore.create(entry) }
}

export function payFromPool(poolId: string, reference: string, allocation: MissionAllocation) {
  const pool = activePool(poolId)
  if (pool.currency !== allocation.currency) refuse('currency_mismatch', `This pool holds ${pool.currency}. Choose a pool that holds ${allocation.currency}.`)
  move(pool, { kind: 'POOL_ALLOCATION_DEBIT', delta_minor: -allocation.amountMinor, reference: reference.trim(), allocation_id: allocation.id })
}

const isOpen = (status: WithdrawalStatus) => status === 'PENDING' || status === 'APPROVED'

const withdrawalOf = (id: string, version: number) => opened(withdrawalStore.get(id), true, version)

const requireSomeoneElse = (...earlier: (PersonRef | null)[]) => {
  if (earlier.some((p) => p?.id === signedInUser.memberId)) {
    refuse('permission_denied', 'Separation of duties prevents you from acting on a record you authored or requested.')
  }
}

const waitingRefund = (id: string, version: number) => {
  const r = opened(refundStore.get(id), true, version)
  if (r.status !== 'WAITING') refuse('invalid_transition', 'This record cannot take that step now.')
  return r
}

function decide(id: string, version: number, status: 'APPROVED' | 'REJECTED', note: string) {
  const w = withdrawalOf(id, version)
  requireSomeoneElse(w.requested_by)
  if (!isOpen(w.status) || w.status === status) refuse('invalid_transition', 'This record cannot take that step now.')
  return toWithdrawal(
    withdrawalStore.update(id, version, { status, decided_by: signedInPerson(), decided_at: new Date().toISOString(), decision_note: note.trim() }),
  )
}

type PoolApi = Pick<
  FinanceApi,
  | 'listPools'
  | 'createPool'
  | 'updatePool'
  | 'archivePool'
  | 'restorePool'
  | 'deposit'
  | 'listRefunds'
  | 'recordRefund'
  | 'confirmRefund'
  | 'rejectRefund'
  | 'listMovements'
  | 'listWithdrawals'
  | 'requestWithdrawal'
  | 'approveWithdrawal'
  | 'rejectWithdrawal'
  | 'executeWithdrawal'
>

export const demoPools: PoolApi = {
  listPools: async (archived, cursor) => {
    allow('finance.pool.view')
    const rows = demoPoolStore.list().filter((p) => Boolean(p.archivedAt) === archived)
    return pageOf(rows.map(toPool), cursor)
  },
  createPool: (input, { key }) =>
    change('finance.pool.manage', key, () => {
      check(poolProblem(input))
      const code = input.code.trim().toUpperCase()
      requireOwnCode(code)
      return toPool(demoPoolStore.create({ code, name: input.name.trim(), currency: input.currency, balance_minor: 0 }))
    }),
  updatePool: (id, changes, { key, version }) =>
    change('finance.pool.manage', key, () => {
      const pool = activePool(id, version)
      const next = { code: pool.code, name: pool.name, currency: pool.currency, ...changes }
      check(poolProblem(next))
      const code = next.code.trim().toUpperCase()
      requireOwnCode(code, id)
      return toPool(demoPoolStore.update(id, version, { code, name: next.name.trim() }))
    }),
  archivePool: (id, reason, { key, version }) =>
    change('finance.pool.manage', key, () => {
      const pool = poolOf(id, version)
      check(reasonProblem(reason))
      if (pool.balance_minor > 0) refuse('conflict', 'This pool still holds money. Move it out before archiving the pool.')
      if (withdrawalStore.list().some((w) => w.fund_pool_id === id && isOpen(w.status))) {
        refuse('conflict', 'This pool has a withdrawal that is not settled. Settle it before archiving the pool.')
      }
      if (refundStore.list().some((r) => r.fund_pool_id === id && r.status === 'WAITING')) {
        refuse('conflict', 'This pool has a refund that waits to be confirmed. Settle that first.')
      }
      return toPool(demoPoolStore.archive(id, version, reason))
    }),
  restorePool: (id, { key, version }) => change('finance.pool.manage', key, () => toPool(demoPoolStore.restore(poolOf(id, version).id, version))),
  deposit: (id, input, { key }) =>
    change('finance.pool.manage', key, () => {
      check(depositProblem(input))
      return toPool(move(activePool(id), { kind: 'POOL_DEPOSIT', delta_minor: input.amount_minor, reference: input.reference.trim() }).pool)
    }),
  listRefunds: async (id, cursor) => {
    allow('finance.pool.view')
    return pageOf(newestFirst(refundStore.list().filter((r) => r.fund_pool_id === poolOf(id).id)).map(toRefund), cursor)
  },
  recordRefund: (id, movementId, input, { key }) =>
    change('finance.pool.manage', key, () => {
      const paid = opened(movementStore.get(movementId), movementStore.get(movementId)?.fund_pool_id === id)
      if (!isPayment(paid)) refuse('conflict', 'Only a paid withdrawal or allocation can be refunded.')
      check(refundProblem(input, refundableOf(paid)))
      return toRefund(
        refundStore.create({
          fund_pool_id: activePool(id).id,
          payment_id: paid.id,
          amount_minor: input.amount_minor,
          reference: input.reference.trim(),
          status: 'WAITING',
          recorded_by: signedInPerson(),
          recorded_at: new Date().toISOString(),
          confirmed_by: null,
          confirmed_at: null,
          movement_id: null,
          rejected_by: null,
          rejected_at: null,
          rejection_reason: '',
        }),
      )
    }),
  confirmRefund: (id, { key, version }) =>
    change('finance.pool.withdrawApprove', key, () => {
      const r = waitingRefund(id, version)
      requireSomeoneElse(r.recorded_by)
      const { allocation_id, withdrawal_id } = paymentOf(r.payment_id)
      const { movement } = move(activePool(r.fund_pool_id), {
        kind: 'POOL_REFUND',
        delta_minor: r.amount_minor,
        reference: r.reference,
        allocation_id,
        withdrawal_id,
        refunds_id: r.payment_id,
      })
      const confirmed = { confirmed_by: signedInPerson(), confirmed_at: movement.recorded_at, movement_id: movement.id }
      return toRefund(refundStore.update(id, version, { status: 'CONFIRMED', ...confirmed }))
    }),
  rejectRefund: (id, reason, { key, version }) =>
    change('finance.pool.manage', key, () => {
      waitingRefund(id, version)
      check(reasonProblem(reason))
      const rejected = { rejected_by: signedInPerson(), rejected_at: new Date().toISOString(), rejection_reason: reason.trim() }
      return toRefund(refundStore.update(id, version, { status: 'REJECTED', ...rejected }))
    }),
  listMovements: async (id, cursor) => {
    allow('finance.pool.view')
    return pageOf(newestFirst(movementStore.list().filter((m) => m.fund_pool_id === poolOf(id).id)).map(toMovement), cursor)
  },

  listWithdrawals: async (id, cursor) => {
    allow('finance.pool.view')
    return pageOf(newestFirst(withdrawalStore.list().filter((w) => w.fund_pool_id === poolOf(id).id)).map(toWithdrawal), cursor)
  },
  requestWithdrawal: (id, input, { key }) =>
    change('finance.pool.withdrawRequest', key, () => {
      const pool = activePool(id)
      check(withdrawalProblem(input))
      return toWithdrawal(
        withdrawalStore.create({
          fund_pool_id: pool.id,
          currency: pool.currency,
          amount_minor: input.amount_minor,
          purpose: input.purpose.trim(),
          reference: input.reference.trim(),
          status: 'PENDING',
          requested_by: signedInPerson(),
          requested_at: new Date().toISOString(),
          decided_by: null,
          decided_at: null,
          decision_note: '',
          executed_by: null,
          executed_at: null,
        }),
      )
    }),
  approveWithdrawal: (id, note, { key, version }) => change('finance.pool.withdrawApprove', key, () => decide(id, version, 'APPROVED', note)),
  rejectWithdrawal: (id, note, { key, version }) =>
    change('finance.pool.withdrawApprove', key, () => {
      check(reasonProblem(note))
      return decide(id, version, 'REJECTED', note)
    }),
  executeWithdrawal: (id, { key, version }) =>
    change('finance.pool.manage', key, () => {
      const w = withdrawalOf(id, version)
      if (w.status !== 'APPROVED') refuse('invalid_transition', 'This record cannot take that step now.')
      requireSomeoneElse(w.requested_by, w.decided_by)
      move(activePool(w.fund_pool_id), { kind: 'POOL_WITHDRAWAL', delta_minor: -w.amount_minor, reference: w.reference, withdrawal_id: w.id })
      return toWithdrawal(withdrawalStore.update(id, version, { status: 'EXECUTED', executed_by: signedInPerson(), executed_at: new Date().toISOString() }))
    }),
}

import { describe, expect, it } from 'vitest'
import { formatDate } from '@/lib/dates'
import { aPeriod, aReopening, aVoucher, ME, OTHER } from '../testLedger'
import { confirmApproveVoucher, periodView, targetText, voucherView, yearEndWarning } from './ledgerViews'

const step = (by: { id: string; name: string }) => ({ by, at: '2026-04-02T08:00:00Z' })

describe('what may happen to a period next', () => {
  it('goes from open, to closed to daily entries, to closed for good', () => {
    expect(periodView(aPeriod(), ME.id)).toMatchObject({ badge: { label: 'Open' }, canSoftClose: true, canAskToClose: false, canCloseForGood: false, canAskToReopen: false })
    const soft = aPeriod({ status: 'SOFT_CLOSE', takes_entries: false, soft_closed: step(ME) })
    expect(periodView(soft, ME.id)).toMatchObject({ canSoftClose: false, canAskToClose: true, canCloseForGood: false, canAskToReopen: true })
  })

  it('never offers someone the approval of what they asked for', () => {
    const asked = aPeriod({ status: 'SOFT_CLOSE', takes_entries: false, soft_closed: step(ME), close_requested: step(ME) })
    expect(periodView(asked, ME.id)).toMatchObject({ canCloseForGood: false, canAskToClose: false })
    expect(periodView(asked, ME.id).ownPart).toContain('someone else approves')
    expect(periodView(asked, OTHER.id)).toMatchObject({ canCloseForGood: true, ownPart: null })

    const mine = aReopening()
    const closed = aPeriod({ status: 'HARD_CLOSED', takes_entries: false, close_requested: step(ME), hard_closed: step(OTHER), reopen_requests: [mine] })
    expect(periodView(closed, ME.id).openable).toEqual([])
    expect(periodView(closed, OTHER.id).openable).toEqual([mine])
    expect(periodView(closed, OTHER.id).detail).toContain('Ada Example asked to open it for 48 hours: Late invoice')
  })

  it('says until when an open again period takes entries, and that it has to be closed after', () => {
    const period = aPeriod({ reopen_expires_at: '2026-04-04T08:00:00Z' })
    expect(periodView(period, ME.id, new Date('2026-04-04T08:00:00.000Z')).badge.label).toBe('Open again')
    const over = periodView(period, ME.id, new Date('2026-04-04T08:00:00.001Z'))
    expect(over).toMatchObject({ badge: { label: 'Time has run out' }, canSoftClose: true })
  })
})

describe('what may happen to a voucher next', () => {
  it.each([
    ['DRAFT', ME.id, ['canCancel', 'canEdit', 'canSubmit']],
    ['DRAFT', OTHER.id, ['canCancel']],
    ['PENDING_APPROVAL', ME.id, ['canCancel']],
    ['PENDING_APPROVAL', OTHER.id, ['canApprove', 'canCancel']],
    ['POSTED', OTHER.id, []],
    ['CANCELLED', OTHER.id, []],
  ] as const)('a %s one, for %s', (status, person, steps) => {
    const view = voucherView(aVoucher({ status }), person)
    const offered = (['canApprove', 'canCancel', 'canEdit', 'canSubmit'] as const).filter((name) => view[name])
    expect(offered).toEqual(steps)
  })
})

it('names the exact period and day a contra-entry goes to', () => {
  const text = targetText({ fiscal_period_id: 'p-4', period_number: 4, period_starts_on: '2026-04-01', period_ends_on: '2026-04-30', accounting_date: '2026-04-01' })
  expect(text).toBe(`It is dated ${formatDate('2026-04-01')}, in period 4, ${formatDate('2026-04-01')} to ${formatDate('2026-04-30')}.`)
})

it('asks an approver about the amount, not only the words', () => {
  expect(confirmApproveVoucher(aVoucher()).title).toBe('Post KES 900.00 to the ledger?')
})

it('warns before the last fiscal year ends, and after', () => {
  const years = ['2026-12-31', '2027-12-31'].map((ends_on, i) => ({ id: `y-${i}`, version: 1, name: ends_on.slice(0, 4), starts_on: `${ends_on.slice(0, 4)}-01-01`, ends_on, periods: [] }))
  expect(yearEndWarning([], '2026-12-29')).toBeNull()
  expect(yearEndWarning(years, '2026-12-29')).toBeNull()
  expect(yearEndWarning(years.slice(0, 1), '2026-11-15')).toBeNull()
  expect(yearEndWarning(years.slice(0, 1), '2026-11-16')).toContain('until you add the next one')
  expect(yearEndWarning(years.slice(0, 1), '2027-01-01')).toContain('ended on')
})

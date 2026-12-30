import { describe, expect, it } from 'vitest'
import { formatDate } from '@/lib/dates'
import type { FiscalPeriod } from '../api/ledgerTypes'
import { aPeriod, aReopening, aVoucher, ME, OTHER } from '../testLedger'
import { confirmApproveVoucher, confirmCancelVoucher, confirmSoftClose, NO_NAMES, periodView, recordingWarning, targetText, voucherView } from './ledgerViews'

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
  expect(confirmApproveVoucher(aVoucher()).consequence).not.toContain('safeguarding')
  expect(confirmApproveVoucher(aVoucher({ is_safeguarding_sealed: true })).consequence).toContain('sealed for safeguarding')
})

describe('recordingWarning', () => {
  const month = (starts_on: string, ends_on: string, extra: Partial<FiscalPeriod> = {}) => aPeriod({ id: starts_on, number: Number(starts_on.slice(5, 7)), starts_on, ends_on, ...extra })
  const aYear = (name: string, periods: FiscalPeriod[]) => ({ id: name, version: 1, name, starts_on: `${name}-01-01`, ends_on: `${name}-12-31`, periods })
  const november = month('2026-11-01', '2026-11-30')
  const december = month('2026-12-01', '2026-12-31')
  const adjustments = month('2026-12-31', '2026-12-31', { number: 13 })
  const thisYear = aYear('2026', [november, december, adjustments])
  const nextYear = aYear('2027', [month('2027-01-01', '2027-01-31')])

  it('is silent while today is in an open month and the last year is far from its end', () => {
    expect(recordingWarning([thisYear, nextYear], '2026-12-29')).toBeNull()
    expect(recordingWarning([thisYear], '2026-11-15')).toBeNull()
  })

  it('says so before there is any fiscal year', () => {
    expect(recordingWarning([], '2026-12-29')).toContain('no money can be recorded')
  })

  it('warns before the last fiscal year ends, and after', () => {
    expect(recordingWarning([thisYear], '2026-11-16')).toContain('until finance staff add the next one')
    expect(recordingWarning([thisYear], '2027-01-01')).toContain('ended on')
  })

  it('says so when today is in no open month, though a later year is there', () => {
    expect(recordingWarning([nextYear], '2026-12-29')).toContain('No fiscal year covers today')
    const closed = aYear('2026', [november, month('2026-12-01', '2026-12-31', { takes_entries: false }), adjustments])
    expect(recordingWarning([closed, nextYear], '2026-12-31')).toContain('takes no daily entries')
  })
})

it('tells whoever closes the current month that recording stops', () => {
  expect(confirmSoftClose(aPeriod(), '2026-04-01').consequence).toContain('counted in the next open period')
  expect(confirmSoftClose(aPeriod(), '2026-03-31').consequence).toContain('no money can be recorded')
})

it('asks for no names in the reason for a cancelled voucher, which is kept for good', () => {
  expect(confirmCancelVoucher(aVoucher())).toMatchObject({ asks: 'Why it is cancelled', hint: NO_NAMES })
})

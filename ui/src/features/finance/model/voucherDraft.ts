import { orgTodayIso } from '@/lib/dates'
import { amountText, toMinor, type Currency } from '@/lib/money'
import type { FiscalPeriod, FiscalYear, LedgerAccount, Voucher, VoucherInput } from '../api/ledgerTypes'
import { FUNCTIONAL_CURRENCY } from './fx'
import type { Amounts } from './ledger'
import { MAX_TEXT } from './validation'

export type Side = 'Debit' | 'Credit'

export interface LineDraft {
  /** Names the row on screen only. */
  readonly key: number
  readonly accountId: string
  readonly side: Side
  readonly currency: Currency
  readonly amount: string
}

export interface VoucherDraft {
  readonly description: string
  readonly periodId: string
  readonly day: string
  readonly isSealed: boolean
  readonly lines: readonly LineDraft[]
}

export const blankLine = (key: number, side: Side): LineDraft => ({ key, accountId: '', side, currency: 'KES', amount: '' })

/** Periods a voucher can still be written for. One that was opened again and ran out takes nothing. */
export const periodsForVouchers = (years: readonly FiscalYear[]): FiscalPeriod[] =>
  years.flatMap((year) => year.periods).filter((p) => p.takes_entries || p.status === 'SOFT_CLOSE')

export const accountsForVouchers = (accounts: readonly LedgerAccount[]) => accounts.filter((a) => a.is_posting_allowed && !a.is_system_control)

/** The day to start from: today when the period has it, and otherwise the period's last day. */
export const dayWithin = (period: Pick<FiscalPeriod, 'starts_on' | 'ends_on'>, today = orgTodayIso()) =>
  today >= period.starts_on && today <= period.ends_on ? today : period.ends_on

export function draftOf(voucher: Voucher | null, periods: readonly FiscalPeriod[], today = orgTodayIso()): VoucherDraft {
  if (voucher) {
    return {
      description: voucher.description,
      periodId: voucher.fiscal_period_id ?? '',
      day: voucher.accounting_date ?? '',
      isSealed: voucher.is_safeguarding_sealed,
      lines: voucher.lines.map((line, key) => ({
        key,
        accountId: line.account_id,
        side: line.debit_minor > 0 ? 'Debit' : 'Credit',
        currency: line.currency,
        amount: amountText(line.debit_minor + line.credit_minor),
      })),
    }
  }
  const current = periods.find((p) => p.number !== 13 && p.starts_on <= today && today <= p.ends_on)
  return { description: '', periodId: current?.id ?? '', day: current ? today : '', isSealed: false, lines: [blankLine(0, 'Debit'), blankLine(1, 'Credit')] }
}

export const amountsOf = (lines: readonly LineDraft[]): Amounts[] =>
  lines.map(({ side, currency, amount }) => {
    const minor = toMinor(amount) ?? 0
    return { currency, debit_minor: side === 'Debit' ? minor : 0, credit_minor: side === 'Credit' ? minor : 0 }
  })

/** What stops a draft from being saved. It need not balance yet: that is asked when it is submitted. */
export function draftProblem({ description, periodId, day, lines }: VoucherDraft, periods: readonly FiscalPeriod[]): string | null {
  if (!description.trim()) return 'Say what this voucher is for.'
  if (description.trim().length > MAX_TEXT) return `Keep the description to ${MAX_TEXT} characters or fewer.`
  const period = periods.find((p) => p.id === periodId)
  if (!period) return 'Choose the fiscal period this belongs to.'
  if (!day || day < period.starts_on || day > period.ends_on) return 'Choose a date within the fiscal period.'
  if (lines.some((line) => !line.accountId)) return 'Choose an account for every line.'
  if (lines.some((line) => !toMinor(line.amount))) return 'Give every line an amount above zero, with at most two decimals.'
  return null
}

/** Whether any amount needs an exchange rate, without which the server refuses the voucher. */
export const needsRate = (lines: readonly LineDraft[]) => lines.some((line) => line.currency !== FUNCTIONAL_CURRENCY)

export const voucherInput = ({ description, periodId, day, isSealed, lines }: VoucherDraft, isCleared: boolean): VoucherInput => ({
  description: description.trim(),
  fiscal_period_id: periodId,
  accounting_date: day,
  ...(isCleared && { is_safeguarding_sealed: isSealed }),
  lines: lines.map(({ accountId, side, currency, amount }) => ({
    account_id: accountId,
    currency,
    [side === 'Debit' ? 'debit_minor' : 'credit_minor']: toMinor(amount) ?? 0,
  })),
})

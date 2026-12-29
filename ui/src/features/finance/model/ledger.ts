/**
 * Double entry on this side of the API: whether an entry balances, and what undoing one would post. The server
 * decides both again. Sums use BigInt, and the server sends them as text, because a year of entries can pass what a
 * number holds exactly.
 */

export const accountCategories = ['ASSET', 'LIABILITY', 'NET_ASSETS', 'REVENUE', 'EXPENSE'] as const
export type AccountCategory = (typeof accountCategories)[number]
export type NormalBalance = 'DEBIT' | 'CREDIT'
export const netAssetClasses = ['WITHOUT_DONOR_RESTRICTIONS', 'WITH_DONOR_RESTRICTIONS'] as const
export type NetAssetClass = (typeof netAssetClasses)[number] | 'NOT_APPLICABLE'
export const functionalExpenseClasses = ['PROGRAMME_SERVICES', 'MANAGEMENT_AND_GENERAL', 'FUNDRAISING'] as const
export type FunctionalExpenseClass = (typeof functionalExpenseClasses)[number] | 'NOT_APPLICABLE'
export type FiscalPeriodStatus = 'OPEN' | 'SOFT_CLOSE' | 'HARD_CLOSED'
export type VoucherStatus = 'DRAFT' | 'PENDING_APPROVAL' | 'POSTED' | 'CANCELLED'
export const ledgerCurrencies = ['KES', 'USD', 'EUR', 'GBP'] as const
export type LedgerCurrency = (typeof ledgerCurrencies)[number]
export const FUNCTIONAL_CURRENCY: LedgerCurrency = 'KES'
export const MIN_LINES = 2
export const MAX_LINES = 100

export const sourceLabels = {
  POOL_DEPOSIT: 'Fund pool deposit',
  POOL_WITHDRAWAL: 'Fund pool withdrawal',
  ALLOCATION_DISBURSEMENT: 'Allocation paid',
  EVENT_RECORD: 'Event record',
  MANUAL_VOUCHER: 'Voucher',
  REVERSAL: 'Reversal',
  YEAR_END_CLOSE: 'Year-end close',
  FX_CONVERSION: 'Currency exchange',
  NET_ASSET_RELEASE: 'Restriction released',
  SCHOLARSHIP_DISBURSEMENT: 'Scholarship paid',
  SCHOLARSHIP_REFUND: 'Scholarship refund',
  VENDOR_INVOICE_ACCRUAL: 'Supplier invoice',
  PAYMENT_EXECUTION: 'Payment',
  IMPREST_ISSUANCE: 'Cash advance',
  IMPREST_SETTLEMENT: 'Cash advance settled',
  SAFEGUARDING_VOUCHER: 'Sealed voucher',
  DONOR_PLEDGE_RECOGNITION: 'Donor pledge',
  DONOR_REMITTANCE_RECEIPT: 'Donor payment received',
  GRANT_OVERHEAD_ALLOCATION: 'Grant overhead',
  GRANT_CLOSEOUT: 'Grant closed',
  BANK_FEE_ADJUSTMENT: 'Bank fees',
  RETURNED_PAYMENT_REVERSAL: 'Payment returned',
} as const
export type JournalSourceKind = keyof typeof sourceLabels

export interface Sides {
  readonly debit_minor: number
  readonly credit_minor: number
}

export interface Amounts extends Sides {
  readonly currency: LedgerCurrency
}

export interface CurrencyBalance {
  readonly currency: LedgerCurrency
  readonly debit: bigint
  readonly credit: bigint
}

/** Debits and credits of each currency, which have to be equal one currency at a time. */
export function balancesOf(lines: readonly Amounts[]): CurrencyBalance[] {
  return ledgerCurrencies.flatMap((currency) => {
    const own = lines.filter((line) => line.currency === currency)
    if (own.length === 0) return []
    return [
      {
        currency,
        debit: own.reduce((sum, line) => sum + BigInt(line.debit_minor), 0n),
        credit: own.reduce((sum, line) => sum + BigInt(line.credit_minor), 0n),
      },
    ]
  })
}

const isOneSided = ({ debit_minor: debit, credit_minor: credit }: Sides) =>
  Number.isSafeInteger(debit) && Number.isSafeInteger(credit) && ((debit > 0 && credit === 0) || (credit > 0 && debit === 0))

/** Why these lines cannot be approved yet; null when they balance. */
export function balanceProblem(lines: readonly Amounts[]): string | null {
  if (lines.length < MIN_LINES) return 'An entry needs at least two lines.'
  if (lines.length > MAX_LINES) return `Keep an entry to ${MAX_LINES} lines or fewer.`
  if (!lines.every(isOneSided)) return 'Give each line an amount above zero, with at most two decimals.'
  const uneven = balancesOf(lines).find(({ debit, credit }) => debit !== credit)
  if (!uneven) return null
  const { currency, debit, credit } = uneven
  const [short, by] = debit < credit ? ['Debits', credit - debit] : ['Credits', debit - credit]
  return `${short} are short by ${moneyText(by, currency)}.`
}

/** What undoing an entry posts: each line in its place, on the other side. */
export const reversalOf = <T extends Sides>(lines: readonly T[]): T[] =>
  lines.map((line) => ({ ...line, debit_minor: line.credit_minor, credit_minor: line.debit_minor }))

/** What an account holds on its own side; below zero when it leans the other way. */
export const heldOn = (normal: NormalBalance, debit: string, credit: string): bigint =>
  normal === 'DEBIT' ? BigInt(debit) - BigInt(credit) : BigInt(credit) - BigInt(debit)

/** "KES 1,234.50", exact at any size. */
export function moneyText(minor: bigint, currency: LedgerCurrency): string {
  const size = minor < 0n ? -minor : minor
  const whole = (size / 100n).toLocaleString('en-KE')
  return `${minor < 0n ? '-' : ''}${currency} ${whole}.${(size % 100n).toString().padStart(2, '0')}`
}

import { formatDate } from '@/lib/dates'
import { formatAmount } from '@/lib/masks'
import { amountText, formatMoney, toMinor, type Currency } from '@/lib/money'
import type { FieldDisplay, FieldLabels } from '@/lib/staleSave'
import type {
  Allocation,
  AllocationInput,
  BudgetLine,
  BudgetLineInput,
  FinancialRecord,
  FinancialRecordInput,
  FundPool,
  FundPoolInput,
} from '../api/types'
import { NO_RESTRICTION, type RestrictionKind } from './budgetGovernance'
import { recipientKindLabel, wordsOf, type BudgetCategory, type RecipientKind, type RecordKind, type SupportKind } from './enums'

export const typedAmount = (minor: number) => formatAmount(amountText(minor))

/** What was typed, in minor units. Text that is not an amount becomes zero, which every form refuses. */
export const minorOf = (typed: string) => toMinor(typed) ?? 0

/** The fields that differ, so a save never touches the rest. */
export function changesOf<T extends object>(before: T, after: T): Partial<T> {
  const changed = (Object.keys(after) as (keyof T)[]).filter((key) => JSON.stringify(before[key]) !== JSON.stringify(after[key]))
  return Object.fromEntries(changed.map((key) => [key, after[key]])) as Partial<T>
}

/** The server takes a new currency only beside its amount, so 500 shillings never silently becomes 500 dollars. */
const withItsAmount = <T extends { currency: Currency; amount_minor: number }>(changes: Partial<T>, after: T): Partial<T> =>
  changes.currency === undefined ? changes : { ...changes, amount_minor: after.amount_minor }

export interface LineValues {
  category: BudgetCategory
  description: string
  currency: Currency
  planned: string
  ceilingId: string
}

export const lineLabels = { category: 'Category', description: 'Description', planned: 'Planned amount', ceilingId: 'Committee budget' } satisfies FieldLabels<LineValues>
export const lineDisplay: FieldDisplay<LineValues> = { category: wordsOf }

export const lineValues = (l: BudgetLine | null): LineValues =>
  l
    ? { category: l.category, description: l.description, currency: l.currency, planned: typedAmount(l.planned_minor), ceilingId: l.governance_line_id ?? '' }
    : { category: 'TRAVEL', description: '', currency: 'KES', planned: '', ceilingId: '' }

export const lineInput = (v: LineValues): BudgetLineInput => ({
  category: v.category,
  description: v.description.trim(),
  currency: v.currency,
  planned_minor: minorOf(v.planned),
  governance_line_id: v.ceilingId || null,
})

export interface RecordValues {
  kind: RecordKind
  lineId: string
  description: string
  counterparty: string
  reference: string
  currency: Currency
  amount: string
  occurredOn: string
}

export const recordLabels = {
  kind: 'Kind',
  lineId: 'Budget line',
  description: 'Description',
  counterparty: 'Paid to or received from',
  reference: 'Receipt or invoice reference',
  currency: 'Currency',
  amount: 'Amount',
  occurredOn: 'Date',
} satisfies FieldLabels<RecordValues>

export const NO_LINE = 'Not charged to a line'

/** Names a line by what it is for and what it holds. A line that is not in the list has been archived. */
export const lineNamer = (lines: readonly BudgetLine[]) => {
  const byId = new Map(lines.map((l) => [l.id, `${l.description} (${formatMoney(l.planned_minor, l.currency)})`]))
  return (id: string) => (id ? (byId.get(id) ?? 'An archived budget line') : NO_LINE)
}

export const recordDisplay = (lineName: (id: string) => string): FieldDisplay<RecordValues> => ({
  kind: wordsOf,
  lineId: lineName,
  occurredOn: formatDate,
})

export const recordValues = (r: FinancialRecord | null): RecordValues =>
  r
    ? {
        kind: r.kind,
        lineId: r.budget_line_id ?? '',
        description: r.description,
        counterparty: r.counterparty,
        reference: r.reference,
        currency: r.currency,
        amount: typedAmount(r.amount_minor),
        occurredOn: r.occurred_on,
      }
    : { kind: 'EXPENSE', lineId: '', description: '', counterparty: '', reference: '', currency: 'KES', amount: '', occurredOn: '' }

export const recordInput = (v: RecordValues): FinancialRecordInput => ({
  kind: v.kind,
  budget_line_id: v.kind === 'EXPENSE' ? v.lineId || null : null,
  description: v.description.trim(),
  counterparty: v.counterparty.trim(),
  reference: v.reference.trim(),
  currency: v.currency,
  amount_minor: minorOf(v.amount),
  occurred_on: v.occurredOn,
})

export const recordChanges = (before: FinancialRecord, after: FinancialRecordInput) =>
  withItsAmount(changesOf(recordInput(recordValues(before)), after), after)

export interface AllocationValues {
  recipientKind: RecipientKind
  studentId: string
  schoolId: string
  need: string
  count: string
  supportKind: SupportKind
  description: string
  currency: Currency
  amount: string
  lineId: string
}

export const allocationLabels = {
  recipientKind: 'Allocated to',
  studentId: 'College student',
  schoolId: 'School',
  need: 'Need',
  count: 'How many it supports',
  supportKind: 'Kind of support',
  description: 'What it pays for',
  currency: 'Currency',
  amount: 'Amount',
  lineId: 'Budget line',
} satisfies FieldLabels<AllocationValues>

export const allocationDisplay = (nameOf: (id: string) => string, lineName: (id: string) => string): FieldDisplay<AllocationValues> => ({
  recipientKind: (kind) => recipientKindLabel[kind],
  studentId: nameOf,
  schoolId: nameOf,
  supportKind: wordsOf,
  lineId: lineName,
})

export const allocationValues = (a: Allocation | null): AllocationValues =>
  a
    ? {
        recipientKind: a.recipient.kind,
        studentId: a.recipient.beneficiary_id ?? '',
        schoolId: a.recipient.school_id ?? '',
        need: a.recipient.need_label,
        count: a.recipient.recipient_count === null ? '' : String(a.recipient.recipient_count),
        supportKind: a.support_kind,
        description: a.description,
        currency: a.currency,
        amount: typedAmount(a.amount_minor),
        lineId: a.budget_line_id ?? '',
      }
    : {
        recipientKind: 'BENEFICIARY',
        studentId: '',
        schoolId: '',
        need: '',
        count: '',
        supportKind: 'SCHOLARSHIP',
        description: '',
        currency: 'KES',
        amount: '',
        lineId: '',
      }

/** Only the fields of the chosen kind are sent, whatever was typed before the kind was changed. */
export const allocationInput = (v: AllocationValues): AllocationInput => ({
  recipient: {
    kind: v.recipientKind,
    beneficiary_id: v.recipientKind === 'BENEFICIARY' ? v.studentId || null : null,
    school_id: v.recipientKind === 'SCHOOL' ? v.schoolId || null : null,
    need_label: v.recipientKind === 'NEED' ? v.need.trim() : null,
    recipient_count: v.recipientKind === 'BENEFICIARY' || !v.count ? null : Number(v.count),
  },
  support_kind: v.supportKind,
  description: v.description.trim(),
  currency: v.currency,
  amount_minor: minorOf(v.amount),
  budget_line_id: v.lineId || null,
})

/** The description may name the person, so the server wants it again whenever the recipient changes. */
export function allocationChanges(before: Allocation, after: AllocationInput): Partial<AllocationInput> {
  const changes = withItsAmount(changesOf(allocationInput(allocationValues(before)), after), after)
  return changes.recipient ? { ...changes, description: after.description } : changes
}

export interface PoolValues {
  code: string
  name: string
  currency: Currency
  kind: RestrictionKind
  categories: BudgetCategory[]
  /** A percentage as typed, or empty for no limit. */
  overhead: string
  from: string
  until: string
}

export const poolLabels = { code: 'Short code', name: 'Name' } satisfies FieldLabels<PoolValues>

const noConditions = { kind: 'UNRESTRICTED', categories: [], overhead: '', from: '', until: '' } satisfies Partial<PoolValues>

/** The conditions are set once, when the pool is opened, so an edit never carries them. */
export const poolValues = (p: FundPool | null): PoolValues =>
  p ? { ...noConditions, code: p.code, name: p.name, currency: p.currency } : { ...noConditions, code: '', name: '', currency: 'KES' }

const bpsOf = (typed: string) => (typed.trim() ? (toMinor(typed) ?? Number.NaN) : null)

export const poolInput = (v: PoolValues): FundPoolInput => ({
  code: v.code.trim().toUpperCase(),
  name: v.name.trim(),
  currency: v.currency,
  restriction:
    v.kind === 'UNRESTRICTED'
      ? NO_RESTRICTION
      : {
          kind: v.kind,
          allowed_committee_ids: [],
          allowed_categories: v.categories,
          max_admin_overhead_bps: bpsOf(v.overhead),
          available_from: v.from || null,
          expires_on: v.until || null,
        },
})

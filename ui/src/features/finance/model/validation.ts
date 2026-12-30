import { partsOfIso } from '@/lib/dates'
import type {
  AllocationInput,
  AllocationRecipientInput,
  BudgetLine,
  BudgetLineInput,
  DepositInput,
  FinancialRecordInput,
  FundPoolInput,
  WithdrawalInput,
} from '../api/types'

export const MAX_TEXT = 300
export const MAX_COUNTERPARTY = 150
export const MAX_REFERENCE = 64
export const MAX_NEED = 80
export const MAX_ALLOCATION_TEXT = 1000
export const MAX_RECIPIENTS = 1_000_000
export const MAX_POOL_CODE = 32
export const MAX_POOL_NAME = 150
export const MIN_SEARCH_LETTERS = 3
/** The server shows no more people than this for one search. */
export const MAX_STUDENTS_FOUND = 20
const MIN_REASON = 3

const amountProblem = (minor: number) =>
  Number.isSafeInteger(minor) && minor > 0 ? null : 'Enter an amount above zero, with at most two decimals.'

const textProblem = (value: string, missing: string, max: number) => {
  if (!value.trim()) return missing
  return value.trim().length > max ? `Keep this to ${max} characters or fewer.` : null
}

/** The server searches for part of a name, or for one whole code. */
export const studentSearchProblem = (search: string) =>
  (search.match(/\p{L}/gu)?.length ?? 0) >= MIN_SEARCH_LETTERS || (/\p{Nd}/u.test(search) && search.trim().length >= MIN_SEARCH_LETTERS)
    ? null
    : `Type at least ${MIN_SEARCH_LETTERS} letters of the name, or the whole code.`

export const reasonProblem = (reason: string) => {
  const { length } = reason.trim()
  if (length < MIN_REASON) return `Give a reason of at least ${MIN_REASON} characters.`
  return length > MAX_TEXT ? `Keep the reason to ${MAX_TEXT} characters or fewer.` : null
}

export const lineProblem = (input: BudgetLineInput) =>
  textProblem(input.description, 'Describe what this budget line is for.', MAX_TEXT) ?? amountProblem(input.planned_minor)

/** `line` is the budget line the record is charged to. `today` is the day where the organization works. */
export function recordProblem(input: FinancialRecordInput, line: Pick<BudgetLine, 'currency'> | null, today: string): string | null {
  const wording =
    textProblem(input.description, 'Describe this record.', MAX_TEXT) ??
    textProblem(input.counterparty, 'Enter who was paid or who paid.', MAX_COUNTERPARTY)
  if (wording) return wording
  if (!partsOfIso(input.occurred_on)) return 'Enter a valid payment date.'
  if (input.occurred_on > today) return 'Payment date cannot be in the future.'
  if (input.budget_line_id && input.kind !== 'EXPENSE') return 'Only expenses are charged to a budget line.'
  if (line && line.currency !== input.currency) return `This budget line is in ${line.currency}. Enter the amount in ${line.currency}.`
  return amountProblem(input.amount_minor)
}

function recipientProblem(to: AllocationRecipientInput): string | null {
  if (to.kind === 'BENEFICIARY') return to.beneficiary_id ? null : 'Find and choose a current student or schoolchild.'
  if (to.kind === 'SCHOOL' && !to.school_id) return 'Choose a school.'
  const naming = to.kind === 'NEED' ? textProblem(to.need_label ?? '', 'Name the need this supports.', MAX_NEED) : null
  if (naming) return naming
  const count = to.recipient_count
  return count !== null && Number.isSafeInteger(count) && count > 0 && count <= MAX_RECIPIENTS
    ? null
    : 'Enter how many people this supports, as a whole number above zero.'
}

export const allocationProblem = (input: AllocationInput) =>
  recipientProblem(input.recipient) ??
  textProblem(input.description, 'Describe what this allocation pays for.', MAX_ALLOCATION_TEXT) ??
  amountProblem(input.amount_minor)

export const poolProblem = (input: FundPoolInput) =>
  textProblem(input.code, 'Give the pool a short code.', MAX_POOL_CODE) ?? textProblem(input.name, 'Give the pool a name.', MAX_POOL_NAME)

export const depositProblem = (input: DepositInput) => amountProblem(input.amount_minor)

/** Asking sets nothing aside, so the balance is checked only when the money is paid out. */
export const withdrawalProblem = (input: WithdrawalInput) =>
  textProblem(input.purpose, 'Say what the money is for.', MAX_TEXT) ?? amountProblem(input.amount_minor)

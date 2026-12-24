import { HIDDEN_CHARACTERS } from '@/lib/authHttp'
import { partsOfIso } from '@/lib/dates'
import type { AwardTerms, CycleInput, PortalChange } from '../api/types'
import { CURRENCIES, type Currency } from './enums'

// The server's own limits. It checks every one of them again.
export const MAX_COURSE = 160
export const MIN_REASON = 3
export const MAX_REASON = 500
export const MAX_LONG_TEXT = 2000
export const MAX_EVIDENCE = 128
export const MAX_CYCLE_LABEL = 64
export const MAX_REVIEWS_NEEDED = 10
export const MAX_CHECKLIST_KEYS = 20
export const MAX_AMOUNT_MINOR = 10 ** 14
export const MAX_SEARCH = 100
const CHECKLIST_KEY = /^[a-z][a-z0-9_]{0,47}$/

export type Problem = string | null

/** The first problem found, in the order the fields are shown. */
export const firstProblem = (...problems: Problem[]): Problem => problems.find((problem) => problem !== null) ?? null

const hidden = (value: string, what: string): Problem =>
  HIDDEN_CHARACTERS.test(value) ? `Remove hidden or formatting characters from ${what}.` : null

function lengthProblem(value: string, what: string, min: number, max: number): Problem {
  const length = value.trim().length
  if (length < min) return length === 0 ? `Enter ${what}.` : `Say a little more in ${what}.`
  return length > max ? `Keep ${what} to ${max} characters or fewer.` : hidden(value, what)
}

export const reasonProblem = (value: string, what = 'the reason'): Problem => lengthProblem(value, what, MIN_REASON, MAX_REASON)
export const longTextProblem = (value: string, what: string): Problem => lengthProblem(value, what, MIN_REASON, MAX_LONG_TEXT)

export const courseProblem = (value: string): Problem => {
  if (!value.trim()) return 'Enter the course and the college or university.'
  if (value.trim().length > MAX_COURSE) return `Keep the course to ${MAX_COURSE} characters or fewer.`
  return hidden(value, 'the course')
}

export const evidenceProblem = (value: string): Problem =>
  value.trim().length > MAX_EVIDENCE ? `Keep the evidence reference to ${MAX_EVIDENCE} characters or fewer.` : hidden(value, 'the evidence reference')

export const searchText = (value: string) => value.replace(new RegExp(HIDDEN_CHARACTERS.source, 'g'), '').slice(0, MAX_SEARCH)

export const newApplicationProblem = (input: { cycleId: string; course: string }): Problem =>
  input.cycleId ? courseProblem(input.course) : 'Choose the scholarship cycle you are applying to.'

export const changeProblem = (input: { course: string; note: string }): Problem =>
  firstProblem(input.note.trim() ? reasonProblem(input.note, 'the note') : 'Say briefly what you changed, so the reviewers can see it.', courseProblem(input.course))

/** A note on its own answers what was asked, and reviewers must read it, so it counts as a change to what they judge. */
export function portalChangeOf(savedCourse: string, input: { course: string; note: string }): PortalChange {
  const [course_label, summary] = [input.course.trim(), input.note.trim()]
  return course_label === savedCourse ? { summary, is_material: true } : { summary, course_label }
}

/** "Fee statement" is stored as `fee_statement`. */
export const checklistKeyOf = (label: string) =>
  label
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')

export const checklistKeysOf = (lines: string) => lines.split('\n').map(checklistKeyOf).filter(Boolean)

const datesProblem = (from: string | null, until: string | null, message: string): Problem => {
  if ((from && !partsOfIso(from)) || (until && !partsOfIso(until))) return 'Enter a valid calendar date.'
  return from && until && until < from ? message : null
}

export function cycleProblem(input: CycleInput): Problem {
  const label = input.label.trim()
  if (!label) return 'Name the cycle, for example PSS 2026.'
  if (label.length > MAX_CYCLE_LABEL) return `Keep the name to ${MAX_CYCLE_LABEL} characters or fewer.`
  const reviews = input.min_required_reviews
  if (!Number.isInteger(reviews) || reviews < 1 || reviews > MAX_REVIEWS_NEEDED) return `Ask for 1 to ${MAX_REVIEWS_NEEDED} recommendations.`
  const keys = input.required_checklist_keys
  if (keys.length > MAX_CHECKLIST_KEYS) return `List at most ${MAX_CHECKLIST_KEYS} checklist items.`
  if (new Set(keys).size !== keys.length) return 'List each checklist item once.'
  if (!keys.every((key) => CHECKLIST_KEY.test(key))) return 'Start each checklist item with a letter and keep it under 48 characters.'
  return firstProblem(hidden(label, 'the name'), datesProblem(input.opens_on, input.closes_on, 'A cycle cannot close before it opens.'))
}

/** "45,000.50" is 4500050. Null when the text is not an amount. */
export function amountToMinor(text: string): number | null {
  const match = /^(\d{1,12})(?:\.(\d{0,2}))?$/.exec(text.replaceAll(',', '').trim())
  if (!match) return null
  return Number(match[1]) * 100 + Number((match[2] ?? '').padEnd(2, '0'))
}

export interface AwardForm {
  startsOn: string
  endsOn: string
  currency: Currency
  amount: string
  conditions: string
}

export function awardFormProblem(form: AwardForm): Problem {
  const amount = form.amount.trim() ? amountToMinor(form.amount) : null
  if (form.amount.trim() && (amount === null || amount <= 0 || amount > MAX_AMOUNT_MINOR)) return 'Enter an amount above zero, with at most two decimals.'
  if (form.conditions.trim().length > MAX_LONG_TEXT) return `Keep the conditions to ${MAX_LONG_TEXT} characters or fewer.`
  return firstProblem(
    datesProblem(form.startsOn || null, form.endsOn || null, 'An award cannot end before it starts.'),
    hidden(form.conditions, 'the conditions'),
  )
}

export function awardTermsOf(form: AwardForm): AwardTerms {
  const amount = form.amount.trim() ? amountToMinor(form.amount) : null
  return {
    starts_on: form.startsOn || null,
    ends_on: form.endsOn || null,
    amount_minor: amount,
    currency: amount === null ? null : form.currency,
    conditions: form.conditions.trim(),
  }
}

/** Only the terms that differ, because the server changes exactly the fields it is sent. */
export function changedTerms(before: { [K in keyof AwardTerms]: AwardTerms[K] | string }, after: AwardTerms): Partial<AwardTerms> {
  const changes: Partial<AwardTerms> = {}
  if ((before.starts_on || null) !== after.starts_on) changes.starts_on = after.starts_on
  if ((before.ends_on || null) !== after.ends_on) changes.ends_on = after.ends_on
  if (before.amount_minor !== after.amount_minor || (before.currency || null) !== after.currency) {
    changes.amount_minor = after.amount_minor
    changes.currency = after.currency
  }
  if (before.conditions !== after.conditions) changes.conditions = after.conditions
  return changes
}

export const isCurrency = (value: string): value is Currency => (CURRENCIES as readonly string[]).includes(value)

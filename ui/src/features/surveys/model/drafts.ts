import type { Condition, Definition, LeafOperator, Question, QuestionKind } from '../api/types'
import { allowedOperators, valuesOf } from './logic'
import { parseNumber } from './numbers'

/** The first of `stem`1, `stem`2 … that is free. */
export function freeId(stem: string, taken: Iterable<string>): string {
  const used = new Set(taken)
  let number = 1
  while (used.has(`${stem}${number}`)) number += 1
  return `${stem}${number}`
}

export function blankQuestion(kind: QuestionKind, id: string): Question {
  const base = { id, label: '', help_text: '', required: true, eligibility_safe: false, bank_version_id: '' }
  const options = ['o1', 'o2'].map((option) => ({ id: option, label: '' }))
  switch (kind) {
    case 'single_select':
      return { ...base, kind, options }
    case 'multi_select':
      return { ...base, kind, options, min_selected: 1, max_selected: null, exclusive: [] }
    case 'likert_scale':
      return { ...base, kind, min_value: 1, max_value: 5, min_label: '', max_label: '', allow_na: false }
    case 'numeric':
      return { ...base, kind, min_value: '0', max_value: '100', scale: 0, unit: '' }
    case 'date':
      return { ...base, kind, earliest: null, latest: null }
    case 'short_text':
      return { ...base, kind, max_length: 280 }
    case 'long_text':
      return { ...base, kind, max_length: 2000 }
    case 'matrix_grid':
      return { ...base, kind, rows: [{ id: 'r1', label: '' }], columns: options, require_all_rows: false }
    case 'evidence_reference':
      return { ...base, kind, max_files: 1 }
    case 'consent_acknowledgment':
      return { ...base, kind, statement_text: '', policy_version: '', must_accept: true, statement_sha256: '' }
  }
}

const idsOf = ({ questions }: Definition) => questions.map(({ id }) => id)

/** Adds a question at the end, under an id that is still free. */
export const withNew = (definition: Definition, question: Question): Definition => {
  const taken = idsOf(definition)
  return { ...definition, questions: [...definition.questions, taken.includes(question.id) ? { ...question, id: freeId('q', taken) } : question] }
}

/**
 * A statement that is reworded gets its digest from the server again. A question that no longer reads as it does in
 * the question bank stops naming the version there.
 */
export function withChanged(definition: Definition, question: Question): Definition {
  const before = definition.questions.find(({ id }) => id === question.id)
  const isCopy = before !== undefined && JSON.stringify({ ...before, required: null }) === JSON.stringify({ ...question, required: null })
  const changed = { ...question, bank_version_id: isCopy ? question.bank_version_id : '' }
  return { ...definition, questions: definition.questions.map((one) => (one.id === question.id ? withFreshDigest(changed, before) : one)) }
}

const withFreshDigest = (question: Question, before: Question | undefined): Question =>
  question.kind === 'consent_acknowledgment' && (before?.kind !== question.kind || before.statement_text !== question.statement_text) ? { ...question, statement_sha256: '' } : question

export const without = ({ questions, rules, ...rest }: Definition, id: string): Definition => ({
  ...rest,
  questions: questions.filter((question) => question.id !== id),
  rules: rules.filter((rule) => rule.question_id !== id),
})

export function moved(definition: Definition, id: string, by: -1 | 1): Definition {
  const from = definition.questions.findIndex((question) => question.id === id)
  const to = from + by
  if (from < 0 || to < 0 || to >= definition.questions.length) return definition
  const questions = [...definition.questions]
  questions.splice(to, 0, ...questions.splice(from, 1))
  return { ...definition, questions }
}

export const conditionOn = ({ rules }: Definition, id: string): Condition | null => rules.find((rule) => rule.question_id === id)?.when ?? null

export function withCondition(definition: Definition, id: string, when: Condition | null): Definition {
  const rules = definition.rules.filter((rule) => rule.question_id !== id)
  return { ...definition, rules: when ? [...rules, { question_id: id, when }] : rules }
}

const EMPTY = { of: [], question: '', value: '', values: [] }

export const groupOf = (op: 'all' | 'any' | 'not', of: Condition[]): Condition => ({ ...EMPTY, op, of })

/** A comparison with `question`, starting from its first possible value. */
export function comparison(question: Question, wanted?: LeafOperator): Condition {
  const operators = allowedOperators(question)
  const op = wanted && operators.includes(wanted) ? wanted : (operators.find((one) => one !== 'is_answered' && one !== 'is_not_answered') ?? 'is_answered')
  const first = valuesOf(question)?.[0]?.id ?? (question.kind === 'numeric' ? question.min_value : '')
  if (op === 'is_answered' || op === 'is_not_answered') return { ...EMPTY, op, question: question.id }
  if (op === 'in' || op === 'not_in' || op === 'contains_any' || op === 'contains_all') return { ...EMPTY, op, question: question.id, values: first ? [first] : [] }
  return { ...EMPTY, op, question: question.id, value: first }
}

const isRepeated = (labels: string[]) => new Set(labels.map((label) => label.trim())).size < labels.length

/** What is missing from a question, or null. The server checks the rest. */
export function questionProblem(question: Question): string | null {
  if (!question.label.trim()) return 'Write the question.'
  switch (question.kind) {
    case 'single_select':
    case 'multi_select':
      return choicesProblem(question.options, 'option')
    case 'matrix_grid':
      return choicesProblem(question.rows, 'row', 1) ?? choicesProblem(question.columns, 'column')
    case 'numeric': {
      const least = parseNumber(question.min_value)
      const most = parseNumber(question.max_value)
      return least === null || most === null || least > most ? 'Give the smallest and the largest number.' : null
    }
    case 'consent_acknowledgment':
      if (!question.statement_text.trim()) return 'Write the statement to accept.'
      return question.policy_version.trim() ? null : 'Name the version of the policy this statement belongs to.'
    default:
      return null
  }
}

function choicesProblem(choices: { label: string }[], what: string, fewest = 2): string | null {
  const labels = choices.map(({ label }) => label)
  if (labels.length < fewest) return `Add at least ${fewest} ${what}s.`
  if (labels.some((label) => !label.trim())) return `Every ${what} needs a text.`
  return isRepeated(labels) ? `Two ${what}s have the same text.` : null
}

/** What is missing from a condition, or null. */
export function conditionProblem(condition: Condition): string | null {
  if (condition.of.length) return condition.of.map(conditionProblem).find((problem) => problem !== null) ?? null
  if (!condition.question) return 'Choose the question each comparison reads.'
  if (condition.op === 'is_answered' || condition.op === 'is_not_answered') return null
  return condition.value || condition.values.some(Boolean) ? null : 'Give each comparison an answer to compare with.'
}

/** Without the empty values left by a list that is still being typed. */
export const tidied = (condition: Condition): Condition => ({ ...condition, of: condition.of.map(tidied), values: condition.values.filter(Boolean) })

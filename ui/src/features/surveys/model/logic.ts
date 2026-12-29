import type { Answer, Answers, Condition, Definition, GroupOperator, LeafOperator, Problem, Question } from '../api/types'
import { isDay, parseNumber } from './numbers'
import { linesOf } from './richText'

// The server decides what is shown and what is accepted. These rules repeat its own so that a person sees the next
// question at once, and api/apps/surveys/domain/fixtures/logic_vectors.json holds both to one behaviour.

export const NOT_APPLICABLE = 'na'
export const NOT_ANSWERED = '…'
const ACCEPTED = 'accepted'
const DECLINED = 'declined'

const GROUPS: ReadonlySet<string> = new Set<GroupOperator>(['all', 'any', 'not'])
const ORDERINGS: ReadonlySet<string> = new Set<LeafOperator>(['gt', 'gte', 'lt', 'lte'])
const ONE_VALUE: ReadonlySet<string> = new Set<LeafOperator>(['eq', 'neq', 'gt', 'gte', 'lt', 'lte'])

const REFERENCE = /\{\{([a-z][a-z0-9_]{0,31})\}\}/g
const REPEATABLE: ReadonlySet<string> = new Set<Question['kind']>(['single_select', 'multi_select', 'likert_scale', 'numeric', 'date', 'short_text'])

/** What a condition compares: one value, or the options chosen. */
type Signal = string | ReadonlySet<string> | null

export const isGroup = (condition: Condition): boolean => GROUPS.has(condition.op)
export const takesOneValue = (op: string): boolean => ONE_VALUE.has(op)
export const isRepeatable = (question: Question): boolean => REPEATABLE.has(question.kind)

export const leavesOf = (condition: Condition): Condition[] => (condition.of.length ? condition.of.flatMap(leavesOf) : [condition])
export const sizeOf = (condition: Condition): number => 1 + condition.of.reduce((sum, part) => sum + sizeOf(part), 0)
export const depthOf = (condition: Condition): number => 1 + Math.max(0, ...condition.of.map(depthOf))

const PRESENCE: readonly LeafOperator[] = ['is_answered', 'is_not_answered']

export function allowedOperators({ kind }: Question): readonly LeafOperator[] {
  switch (kind) {
    case 'likert_scale':
    case 'numeric':
    case 'date':
      return [...PRESENCE, 'eq', 'neq', 'gt', 'gte', 'lt', 'lte', 'in', 'not_in']
    case 'single_select':
    case 'consent_acknowledgment':
      return [...PRESENCE, 'eq', 'neq', 'in', 'not_in']
    case 'multi_select':
      return [...PRESENCE, 'contains_any', 'contains_all']
    default:
      return PRESENCE
  }
}

export function scalePoints(question: Extract<Question, { kind: 'likert_scale' }>): string[] {
  const numbers = Array.from({ length: question.max_value - question.min_value + 1 }, (_, index) => String(question.min_value + index))
  return question.allow_na ? [...numbers, NOT_APPLICABLE] : numbers
}

/** The values a condition can be compared with, where there are only so many. Null where any number or day will do. */
export function valuesOf(question: Question): { id: string; label: string }[] | null {
  switch (question.kind) {
    case 'single_select':
    case 'multi_select':
      return question.options
    case 'likert_scale':
      return scalePoints(question).map((id) => ({ id, label: id === NOT_APPLICABLE ? 'Not applicable' : id }))
    case 'consent_acknowledgment':
      return [
        { id: ACCEPTED, label: 'Accepted' },
        { id: DECLINED, label: 'Declined' },
      ]
    default:
      return null
  }
}

function takesValue(question: Question, op: string, value: string): boolean {
  if (question.kind === 'numeric') return parseNumber(value) !== null && (value.split('.')[1] ?? '').length <= question.scale
  if (question.kind === 'date') return isDay(value)
  if (value === NOT_APPLICABLE && question.kind === 'likert_scale' && ORDERINGS.has(op)) return false
  return (valuesOf(question) ?? []).some(({ id }) => id === value)
}

function signalOf(question: Question, answer: Answer | undefined): Signal {
  if (answer === undefined) return null
  if (typeof answer === 'string') return answer
  if (Array.isArray(answer)) return question.kind === 'multi_select' ? new Set(answer) : ACCEPTED
  if (question.kind === 'consent_acknowledgment') return answer.accepted === true ? ACCEPTED : DECLINED
  return ACCEPTED
}

function order(question: Question, left: string, right: string): number {
  // Days written as YYYY-MM-DD sort in order as text. Numbers do not, and 1.50 is 1.5.
  const isNumber = question.kind === 'numeric' || question.kind === 'likert_scale'
  const a = isNumber ? parseNumber(left) : null
  const b = isNumber ? parseNumber(right) : null
  const [x, y] = a === null || b === null ? [left, right] : [a, b]
  if (x === y) return 0
  return x < y ? -1 : 1
}

function compares(op: string, question: Question, found: string, value: string): boolean {
  if (ORDERINGS.has(op) && (found === NOT_APPLICABLE || value === NOT_APPLICABLE)) return false
  const at = order(question, found, value)
  switch (op) {
    case 'eq':
      return at === 0
    case 'neq':
      return at !== 0
    case 'gt':
      return at > 0
    case 'gte':
      return at >= 0
    case 'lt':
      return at < 0
    default:
      return at <= 0
  }
}

function leafHolds(leaf: Condition, question: Question, found: Signal): boolean {
  if (leaf.op === 'is_not_answered') return found === null
  if (found === null) return false
  if (leaf.op === 'is_answered') return true
  if (typeof found !== 'string') return leaf.op === 'contains_any' ? leaf.values.some((value) => found.has(value)) : leaf.values.every((value) => found.has(value))
  if (leaf.op === 'in') return leaf.values.some((value) => compares('eq', question, found, value))
  if (leaf.op === 'not_in') return leaf.values.every((value) => compares('neq', question, found, value))
  return compares(leaf.op, question, found, leaf.value)
}

function holds(condition: Condition, leaf: (one: Condition) => boolean): boolean {
  switch (condition.op) {
    case 'all':
      return condition.of.every((part) => holds(part, leaf))
    case 'any':
      return condition.of.some((part) => holds(part, leaf))
    case 'not':
      return !holds(condition.of[0], leaf)
    default:
      return leaf(condition)
  }
}

/** The questions someone with these answers is shown. An answer to a hidden question counts as no answer. */
export function visibleQuestions({ questions, rules }: Pick<Definition, 'questions' | 'rules'>, answers: Answers): Question[] {
  const conditions = new Map(rules.map((rule) => [rule.question_id, rule.when]))
  const known = new Map<string, { question: Question; found: Signal }>()
  const leaf = (one: Condition) => {
    const read = known.get(one.question)
    return read ? leafHolds(one, read.question, read.found) : one.op === 'is_not_answered'
  }
  return questions.filter((question) => {
    const condition = conditions.get(question.id)
    if (condition && !holds(condition, leaf)) return false
    known.set(question.id, { question, found: signalOf(question, Object.hasOwn(answers, question.id) ? answers[question.id] : undefined) })
    return true
  })
}

export const referencesIn = (text: string): string[] => [...text.matchAll(REFERENCE)].map((match) => match[1])

/** The earlier questions whose answers this question's text repeats, each named once. */
export const repeatedIn = (question: Question): string[] => [...new Set([...referencesIn(question.label), ...referencesIn(question.help_text)])]

function hasStrayBraces(text: string): boolean {
  const rest = text.replace(REFERENCE, '')
  return rest.includes('{{') || rest.includes('}}')
}

function spoken(question: Question, answer: Answer | undefined): string {
  if (answer === undefined) return NOT_ANSWERED
  switch (question.kind) {
    case 'single_select':
      return question.options.find(({ id }) => id === answer)?.label ?? NOT_ANSWERED
    case 'multi_select':
      return (
        question.options
          .filter(({ id }) => Array.isArray(answer) && answer.includes(id))
          .map(({ label }) => label)
          .join(', ') || NOT_ANSWERED
      )
    case 'likert_scale':
      return answer === NOT_APPLICABLE ? 'Not applicable' : String(answer)
    case 'numeric':
      return `${String(answer)} ${question.unit}`.trim()
    case 'date':
    case 'short_text':
      return String(answer)
    default:
      return NOT_ANSWERED
  }
}

/** `text` with each reference replaced once, so an answer that looks like a reference stays as typed. */
export function pipe(text: string, shown: readonly Question[], answers: Answers): string {
  return text.replace(REFERENCE, (_, id: string) => {
    const question = shown.find((one) => one.id === id)
    return question ? spoken(question, Object.hasOwn(answers, id) ? answers[id] : undefined) : NOT_ANSWERED
  })
}

/** The questions each question reads, in its condition or its text. */
export function dependencies({ questions, rules }: Definition): Map<string, { condition: Set<string>; text: Set<string> }> {
  const ids = new Set(questions.map(({ id }) => id))
  const conditions = new Map(rules.map((rule) => [rule.question_id, rule.when]))
  const known = (names: string[]) => new Set(names.filter((name) => ids.has(name)))
  return new Map(
    questions.map((question) => {
      const condition = conditions.get(question.id)
      return [question.id, { condition: known(condition ? leavesOf(condition).map((leaf) => leaf.question) : []), text: known(repeatedIn(question)) }]
    }),
  )
}

/** The questions left waiting once every question that waits for nothing has been taken away, over and over. */
function waitingForThemselves(reads: ReadonlyMap<string, ReadonlySet<string>>): Set<string> {
  const waiting = new Map([...reads].map(([name, needs]) => [name, new Set(needs)]))
  const readers = new Map<string, string[]>()
  for (const [name, needs] of reads) for (const need of needs) readers.set(need, [...(readers.get(need) ?? []), name])
  const ready = [...waiting].filter(([, needs]) => needs.size === 0).map(([name]) => name)
  for (let name = ready.pop(); name !== undefined; name = ready.pop()) {
    waiting.delete(name)
    for (const reader of readers.get(name) ?? []) {
      const needs = waiting.get(reader)
      if (needs?.delete(name) && needs.size === 0) ready.push(reader)
    }
  }
  return new Set(waiting.keys())
}

const problem = (code: string, question_id: string, message: string): Problem => ({ code, question_id, message })

/**
 * What is wrong with how questions refer to each other. Whether every question can be reached takes trying answers,
 * which only the server does.
 */
export function shapeProblems(definition: Definition): Problem[] {
  const { questions, rules } = definition
  if (!questions.length) return [problem('no_questions', '', 'Add a question first.')]
  const byId = new Map(questions.map((question) => [question.id, question]))
  const found: Problem[] = []

  for (const { question_id: target, when } of rules) {
    if (!byId.has(target)) found.push(problem('unknown_question', target, `A condition is set on “${target}”, which is not there.`))
    for (const leaf of leavesOf(when)) {
      const question = byId.get(leaf.question)
      if (!question) found.push(problem('unknown_question', target, `The condition reads “${leaf.question}”, which is not there.`))
      else if (!(allowedOperators(question) as readonly string[]).includes(leaf.op)) found.push(problem('operator_not_allowed', target, `This comparison cannot be used with “${leaf.question}”.`))
      else if ([leaf.value, ...leaf.values].some((value) => value && !takesValue(question, leaf.op, value))) {
        found.push(problem('value_not_allowed', target, `“${leaf.question}” cannot be compared with this value.`))
      }
    }
  }

  if ([definition.title, ...definition.steps.map(({ title }) => title), ...linesOf(definition.introduction)].some((text) => /\{\{|\}\}/.test(text))) {
    found.push(problem('stray_braces', '', 'Titles and the introduction cannot repeat an answer. A figure takes single braces.'))
  }

  for (const question of questions) {
    for (const text of [question.label, question.help_text]) {
      if (hasStrayBraces(text)) found.push(problem('stray_braces', question.id, 'Repeat an answer by writing {{question_id}}, without spaces.'))
      for (const name of referencesIn(text)) {
        const repeated = byId.get(name)
        if (!repeated) found.push(problem('unknown_question', question.id, `The text repeats “${name}”, which is not there.`))
        else if (!isRepeatable(repeated)) found.push(problem('answer_cannot_be_repeated', question.id, `The answer to “${name}” cannot be repeated.`))
      }
    }
  }

  const reads = new Map([...dependencies(definition)].map(([name, { condition, text }]) => [name, new Set([...condition, ...text])]))
  const circular = waitingForThemselves(reads)
  const position = new Map(questions.map(({ id }, index) => [id, index]))
  for (const [name, needs] of reads) {
    const at = position.get(name) ?? 0
    if (circular.has(name)) found.push(problem('cycle', name, 'This question depends on itself, directly or through others.'))
    else if ([...needs].some((need) => (position.get(need) ?? 0) >= at)) found.push(problem('not_earlier', name, 'A question can only depend on questions before it.'))
  }
  return found
}

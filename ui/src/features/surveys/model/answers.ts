import { addDays } from '@/lib/dates'
import type { Answer, Answers, DateBound, Definition, Question } from '../api/types'
import { scalePoints, visibleQuestions } from './logic'
import { isDay, parseNumber, writeNumber } from './numbers'

const DAY_MS = 86_400_000

export type Checked = { answer: Answer | null } | { problem: string }

const day = (bound: DateBound, today: string) => (bound.days_from_today === null ? bound.on : addDays(today, bound.days_from_today))

/** `raw` as the server will keep it, or why it will be refused. An empty answer is null. */
export function checkAnswer(question: Question, raw: Answer | undefined, today: string): Checked {
  if (raw === undefined) return { answer: null }
  if (typeof raw === 'string') return checkText(question, raw.trim(), today)
  if (Array.isArray(raw)) return checkList(question, raw)
  return checkFields(question, raw)
}

function checkText(question: Question, text: string, today: string): Checked {
  if (!text) return { answer: null }
  switch (question.kind) {
    case 'single_select':
      return question.options.some(({ id }) => id === text) ? { answer: text } : { problem: 'Choose one of the options.' }
    case 'likert_scale':
      return scalePoints(question).includes(text) ? { answer: text } : { problem: `Choose a number from ${question.min_value} to ${question.max_value}.` }
    case 'numeric':
      return checkNumber(question, text)
    case 'date':
      return checkDay(question, text, today)
    case 'short_text':
    case 'long_text':
      return Array.from(text).length > question.max_length ? { problem: `Keep this to ${question.max_length} characters or fewer.` } : { answer: text }
    default:
      return { answer: null }
  }
}

function checkNumber(question: Extract<Question, { kind: 'numeric' }>, text: string): Checked {
  const number = parseNumber(text)
  if (number === null || (text.split('.')[1] ?? '').length > question.scale) {
    return { problem: question.scale ? `Enter a number with up to ${question.scale} digits after the point.` : 'Enter a whole number.' }
  }
  const least = parseNumber(question.min_value)
  const most = parseNumber(question.max_value)
  if ((least !== null && number < least) || (most !== null && number > most)) return { problem: `Enter a number from ${question.min_value} to ${question.max_value}.` }
  return { answer: writeNumber(number, question.scale) }
}

function checkDay(question: Extract<Question, { kind: 'date' }>, text: string, today: string): Checked {
  if (!isDay(text)) return { problem: 'Enter a full date.' }
  if (question.earliest && text < day(question.earliest, today)) return { problem: 'This date is too early.' }
  if (question.latest && text > day(question.latest, today)) return { problem: 'This date is too late.' }
  return { answer: text }
}

function checkList(question: Question, chosen: string[]): Checked {
  if (!chosen.length) return { answer: null }
  if (question.kind === 'evidence_reference') return chosen.length > question.max_files ? { problem: `Attach up to ${question.max_files} files.` } : { answer: chosen }
  if (question.kind !== 'multi_select') return { answer: null }
  if (chosen.some((id) => question.exclusive.includes(id))) return chosen.length > 1 ? { problem: 'One of these options can only be chosen on its own.' } : { answer: chosen }
  const most = question.max_selected ?? question.options.length - question.exclusive.length
  if (chosen.length < question.min_selected || chosen.length > most) return { problem: `Choose from ${question.min_selected} to ${most} options.` }
  return { answer: question.options.filter(({ id }) => chosen.includes(id)).map(({ id }) => id) }
}

function checkFields(question: Question, fields: Record<string, string | boolean>): Checked {
  if (question.kind === 'consent_acknowledgment') {
    if (!('accepted' in fields)) return { answer: null }
    return question.must_accept && fields.accepted !== true ? { problem: 'You need to accept this statement to send the survey.' } : { answer: fields }
  }
  if (question.kind !== 'matrix_grid') return { answer: null }
  const rows = Object.entries(fields).filter(([, column]) => column !== '')
  if (!rows.length) return { answer: null }
  return question.require_all_rows && rows.length < question.rows.length ? { problem: 'Answer every row.' } : { answer: Object.fromEntries(rows) }
}

export interface Reading {
  /** The questions these answers lead to. */
  shown: Question[]
  /** The answers that count, as the server will keep them, for the questions shown. */
  answers: Answers
  /** What still stops the survey from being sent, by question. */
  problems: Record<string, string>
}

/** Sent answers with the files put back among them, since a file can decide which questions were asked. */
export function withFiles(answers: Answers, files: readonly { question_id: string; document_id: string }[]): Answers {
  const all = { ...answers }
  for (const { question_id, document_id } of files) {
    const before = all[question_id]
    all[question_id] = [...(Array.isArray(before) ? before : []), document_id]
  }
  return all
}

/** The server's date once the device has gone from one day to another. The device's own date may be wrong, so only the days that passed count. */
export const serverDay = (server: string, deviceThen: string, deviceNow: string) => addDays(server, Math.round((Date.parse(deviceNow) - Date.parse(deviceThen)) / DAY_MS))

/** What the answers typed so far amount to. */
export function readAnswers(definition: Definition, typed: Answers, today: string): Reading {
  const valid: Answers = {}
  const refused: Record<string, string> = {}
  for (const question of definition.questions) {
    const checked = checkAnswer(question, typed[question.id], today)
    if ('problem' in checked) refused[question.id] = checked.problem
    else if (checked.answer !== null) valid[question.id] = checked.answer
  }
  const shown = visibleQuestions(definition, valid)
  const answers: Answers = {}
  const problems: Record<string, string> = {}
  for (const { id, required } of shown) {
    if (id in refused) problems[id] = refused[id]
    else if (id in valid) answers[id] = valid[id]
    else if (required) problems[id] = 'Answer this question.'
  }
  return { shown, answers, problems }
}

export const isEmpty = (answer: Answer) => (typeof answer === 'string' ? !answer.trim() : Object.keys(answer).length === 0)

/** Everything typed, including what a later change of mind has hidden, so that changing back brings it back. */
export const typedAnswers = (typed: Answers): Answers => Object.fromEntries(Object.entries(typed).filter(([, answer]) => !isEmpty(answer)))

const inOrder = (value: unknown): unknown =>
  value !== null && typeof value === 'object' && !Array.isArray(value) ? Object.fromEntries(Object.entries(value).sort(([a], [b]) => a.localeCompare(b)).map(([name, part]) => [name, inOrder(part)])) : value

const plain = (typed: Answers) => JSON.stringify(inOrder(Object.fromEntries(Object.entries(typedAnswers(typed)).map(([id, answer]) => [id, typeof answer === 'string' ? answer.trim() : answer]))))

export const sameAnswers = (one: Answers, other: Answers): boolean => plain(one) === plain(other)

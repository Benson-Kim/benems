import { formatDate } from '@/lib/dates'
import type { Answer, Question } from '../api/types'
import { NOT_APPLICABLE } from './logic'

const labelIn = (choices: { id: string; label: string }[], id: unknown) => choices.find((choice) => choice.id === id)?.label ?? String(id)

/** An answer in words, one line for each part. Files are listed apart, by name. */
export function inWords(question: Question, answer: Answer | undefined): string[] {
  if (answer === undefined) return []
  if (typeof answer === 'string') {
    if (question.kind === 'single_select') return [labelIn(question.options, answer)]
    if (question.kind === 'date') return [formatDate(answer)]
    if (question.kind === 'numeric') return [`${answer} ${question.unit}`.trim()]
    return [question.kind === 'likert_scale' && answer === NOT_APPLICABLE ? 'Not applicable' : answer]
  }
  if (Array.isArray(answer)) return question.kind === 'multi_select' ? answer.map((id) => labelIn(question.options, id)) : []
  if (question.kind === 'consent_acknowledgment') return [answer.accepted === true ? 'Accepted' : 'Not accepted']
  if (question.kind !== 'matrix_grid') return []
  return question.rows.filter(({ id }) => id in answer).map(({ id, label }) => `${label}: ${labelIn(question.columns, answer[id])}`)
}

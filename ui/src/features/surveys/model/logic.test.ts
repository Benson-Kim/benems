import { describe, expect, it } from 'vitest'
import type { Answers, Condition, Definition, Question } from '../api/types'
import { depthOf, pipe, shapeProblems, sizeOf, visibleQuestions } from './logic'

const BLANK = { help_text: '', required: true, min_value: 1, max_value: 5, allow_na: false, scale: 0, unit: '', min_selected: 1, max_selected: null, exclusive: [] }

interface Vectors {
  definitions: Record<string, Definition>
  evaluation: { name: string; definition: string; answers: Answers; visible: string[]; piped?: Record<string, string> }[]
  graphs: { name: string; definition: string; problems: { code: string; question_id: string }[] }[]
}

const files = import.meta.glob<string>('../../../../../api/apps/surveys/domain/fixtures/logic_vectors.json', { query: '?raw', import: 'default', eager: true })
const { definitions: written, evaluation, graphs } = JSON.parse(Object.values(files)[0]) as Vectors

// The cases leave out what the server fills in before it sends a definition
const whole = (condition: Partial<Condition>): Condition => ({ op: 'all', question: '', value: '', values: [], ...condition, of: (condition.of ?? []).map(whole) })
const definitions = Object.fromEntries(
  Object.entries(written).map(([name, { introduction = '', questions, rules = [], steps = [], ...rest }]) => [
    name,
    { ...rest, introduction, steps, questions: questions.map((question) => ({ ...BLANK, ...question }) as Question), rules: rules.map(({ question_id, when }) => ({ question_id, when: whole(when) })) },
  ]),
) as Record<string, Definition>
/** Only the server tries answers to find out whether a question can be reached. */
const NEEDS_ANSWERS_TRIED = new Set(['never_shown', 'repeated_answer_may_be_hidden'])

describe('the cases the server is held to as well', () => {
  it.each(evaluation)('shows the same questions: $name', ({ definition, answers, visible, piped = {} }) => {
    const shown = visibleQuestions(definitions[definition], answers)
    expect(shown.map(({ id }) => id)).toEqual(visible)
    for (const [id, text] of Object.entries(piped)) expect(pipe(shown.find((question) => question.id === id)?.label ?? '', shown, answers)).toBe(text)
  })

  it.each(graphs)('finds the same problems: $name', ({ definition, problems }) => {
    const told = (found: { code: string; question_id: string }[]) => found.map(({ code, question_id }) => ({ code, question_id })).filter(({ code }) => !NEEDS_ANSWERS_TRIED.has(code))
    expect(told(shapeProblems(definitions[definition]))).toEqual(told(problems))
  })
})

it('repeats an answer as typed, never as another reference', () => {
  const { questions } = definitions.work
  const [first] = questions.filter(({ kind }) => kind === 'short_text')
  expect(pipe(`{{${first.id}}}`, questions, { [first.id]: `{{${first.id}}} <b>$&</b>` })).toBe(`{{${first.id}}} <b>$&</b>`)
})

it('measures a condition the way the limits count it', () => {
  const nested = whole({ op: 'all', of: [whole({ op: 'not', of: [whole({ op: 'is_answered', question: 'a' })] }), whole({ op: 'is_answered', question: 'b' })] })
  expect([sizeOf(nested), depthOf(nested)]).toEqual([4, 3])
})

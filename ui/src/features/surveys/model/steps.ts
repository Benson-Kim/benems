import type { Definition, Question, Step } from '../api/types'

const inOrder = (definition: Definition, steps: Step[]): Definition => {
  const place = new Map(definition.questions.map(({ id }, index) => [id, index]))
  return { ...definition, steps: [...steps].sort((a, b) => (place.get(a.first_question) ?? 0) - (place.get(b.first_question) ?? 0)) }
}

const startsAt = (steps: readonly Step[], from: string, to: string) => steps.map((step) => (step.first_question === from ? { ...step, first_question: to } : step))

export const stepAt = ({ steps }: Definition, id: string): Step | undefined => steps.find(({ first_question }) => first_question === id)

/** Starts a step at a question. The questions before the first one started become a step too. */
export function withStep(definition: Definition, id: string): Definition {
  const { questions, steps } = definition
  if (stepAt(definition, id)) return definition
  const starts = steps.length || questions[0].id === id ? [id] : [questions[0].id, id]
  return inOrder(definition, [...steps, ...starts.map((first_question, index) => ({ title: `Step ${steps.length + index + 1}`, first_question }))])
}

export const withStepTitle = (definition: Definition, id: string, title: string): Definition => ({
  ...definition,
  steps: definition.steps.map((step) => (step.first_question === id ? { ...step, title } : step)),
})

/** Its questions join the step before it, or the one after it when it was the first. */
export function withoutStep(definition: Definition, id: string): Definition {
  const [first, ...others] = definition.steps.filter((step) => step.first_question !== id)
  return { ...definition, steps: first ? [{ ...first, first_question: definition.questions[0].id }, ...others] : [] }
}

/** The steps once a question is gone. A step keeps its title for the questions left in it. */
export function stepsWithout(definition: Definition, id: string): Step[] {
  const next = definition.questions[definition.questions.findIndex((question) => question.id === id) + 1]
  if (!stepAt(definition, id) || (next && !stepAt(definition, next.id))) return next ? startsAt(definition.steps, id, next.id) : definition.steps
  return definition.steps.filter((step) => step.first_question !== id)
}

/**
 * Moves a question past its neighbour. At the edge of a step it crosses into the next one instead, unless it is alone in
 * its step: then the step moves with it.
 */
export function moved(definition: Definition, id: string, by: -1 | 1): Definition {
  const { questions, steps } = definition
  const from = questions.findIndex((question) => question.id === id)
  const neighbour = questions[from + by]
  if (from < 0 || !neighbour) return definition

  const starts = Boolean(stepAt(definition, id))
  const after = questions[from + 1]
  const isAlone = starts && (!after || Boolean(stepAt(definition, after.id)))
  if (!isAlone && by === -1 && starts) return { ...definition, steps: startsAt(steps, id, after.id) }
  if (!isAlone && by === 1 && stepAt(definition, neighbour.id)) return { ...definition, steps: startsAt(steps, neighbour.id, id) }

  const reordered = [...questions]
  reordered.splice(from + by, 0, ...reordered.splice(from, 1))
  const first = by === -1 ? neighbour.id : id
  const second = by === -1 ? id : neighbour.id
  const kept = isAlone || stepAt(definition, second) ? steps : startsAt(steps, first, second)
  return inOrder({ ...definition, questions: reordered }, kept)
}

export interface ShownStep {
  key: string
  title: string
  questions: Question[]
}

/** The steps that have a question to answer. A survey without steps is one step without a title. */
export function shownSteps({ questions, steps }: Definition, shown: readonly Question[]): ShownStep[] {
  if (!steps.length) return [{ key: '', title: '', questions: [...shown] }]
  const visible = new Set(shown.map(({ id }) => id))
  const found = steps.map(({ title, first_question }) => ({ key: first_question, title, questions: [] as Question[] }))
  let at = 0
  for (const question of questions) {
    if (found[at + 1]?.key === question.id) at += 1
    if (visible.has(question.id)) found[at].questions.push(shown.find(({ id }) => id === question.id) ?? question)
  }
  const kept = found.filter((step) => step.questions.length > 0)
  return kept.length ? kept : found.slice(0, 1)
}

import { describe, expect, it } from 'vitest'
import type { Definition } from '../api/types'
import { aDefinition, aText } from '../testRecords'
import { without } from './drafts'
import { moved, shownSteps, withoutStep, withStep, withStepTitle } from './steps'

/** Written as `A: q1 q2 | B: q3`. */
function survey(text: string): Definition {
  const parts = text.split(' | ').map((part) => part.split(/:? /))
  const questions = parts.flatMap(([, ...ids]) => ids.map((id) => aText(id)))
  return { ...aDefinition(questions), steps: parts.map(([title, first_question]) => ({ title, first_question })) }
}

const written = (definition: Definition) => shownSteps(definition, definition.questions).map(({ title, questions }) => `${title}: ${questions.map(({ id }) => id).join(' ')}`).join(' | ')

describe('the steps of a survey', () => {
  it('are none until the author starts one, and then cover every question', () => {
    const plain = aDefinition([aText('q1'), aText('q2'), aText('q3')])
    expect(shownSteps(plain, plain.questions)).toMatchObject([{ title: '', questions: [{ id: 'q1' }, { id: 'q2' }, { id: 'q3' }] }])
    expect(written(withStep(plain, 'q1'))).toBe('Step 1: q1 q2 q3')
    const two = withStep(plain, 'q3')
    expect(written(two)).toBe('Step 1: q1 q2 | Step 2: q3')
    expect(written(withStep(two, 'q2'))).toBe('Step 1: q1 | Step 3: q2 | Step 2: q3')
    expect(withStep(two, 'q3')).toBe(two)
  })

  it('are renamed and removed without losing a question', () => {
    const three = survey('A: q1 | B: q2 q3 | C: q4')
    expect(written(withStepTitle(three, 'q2', 'Money'))).toBe('A: q1 | Money: q2 q3 | C: q4')
    expect(written(withoutStep(three, 'q2'))).toBe('A: q1 q2 q3 | C: q4')
    expect(written(withoutStep(three, 'q1'))).toBe('B: q1 q2 q3 | C: q4')
    expect(withoutStep(survey('A: q1 q2'), 'q1').steps).toEqual([])
  })

  it.each([
    ['A: q1 q2 | B: q3 q4', 'q2', -1, 'A: q2 q1 | B: q3 q4'],
    ['A: q1 q2 | B: q3 q4', 'q1', 1, 'A: q2 q1 | B: q3 q4'],
    ['A: q1 q2 | B: q3 q4', 'q3', 1, 'A: q1 q2 | B: q4 q3'],
    ['A: q1 q2 | B: q3 q4', 'q3', -1, 'A: q1 q2 q3 | B: q4'],
    ['A: q1 q2 | B: q3 q4', 'q2', 1, 'A: q1 | B: q2 q3 q4'],
    ['A: q1 q2 | B: q3', 'q3', -1, 'A: q1 | B: q3 q2'],
    ['A: q1 | B: q2', 'q2', -1, 'B: q2 | A: q1'],
    ['A: q1 | B: q2 q3', 'q1', 1, 'B: q2 | A: q1 q3'],
    ['A: q1 q2 | B: q3', 'q3', 1, 'A: q1 q2 | B: q3'],
  ] as const)('of %s, moving %s by %i, become %s', (before, id, by, after) => {
    expect(written(moved(survey(before), id, by))).toBe(after)
  })

  it.each([
    ['q1', 'A: q2 | B: q3'],
    ['q2', 'A: q1 | B: q3'],
    ['q3', 'A: q1 q2'],
  ])('keep their title when %s is removed, unless nothing is left', (id, after) => {
    expect(written(without(survey('A: q1 q2 | B: q3'), id))).toBe(after)
  })

  it('start at the first question when the first step is emptied', () => {
    expect(written(without(survey('A: q1 | B: q2 q3'), 'q1'))).toBe('B: q2 q3')
  })

  it('leave out a step whose questions are all hidden', () => {
    const definition = survey('A: q1 | B: q2 | C: q3')
    expect(shownSteps(definition, definition.questions.filter(({ id }) => id !== 'q2')).map(({ title }) => title)).toEqual(['A', 'C'])
    expect(shownSteps(definition, []).map(({ title }) => title)).toEqual(['A'])
  })
})

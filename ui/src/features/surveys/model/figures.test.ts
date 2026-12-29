import { expect, it } from 'vitest'
import type { Definition, Figure } from '../api/types'
import { mentionOf, withFigures } from './figures'
import { blankQuestion } from './drafts'

const HELPED: Figure = { key: 'helped_people', label: 'People helped', words: '1,234' }

const survey = (text: string): Definition => ({ title: text, introduction: text, questions: [{ ...blankQuestion('single_select', 'q1'), label: text, help_text: text }], rules: [], steps: [] })

it('writes a figure into the introduction, a question and its help, and nowhere else', () => {
  const { title, introduction, questions } = withFigures(survey(`We help ${mentionOf(HELPED)} people.`), [HELPED])
  expect([introduction, questions[0].label, questions[0].help_text]).toEqual(Array(3).fill('We help 1,234 people.'))
  expect(title).toBe('We help {helped_people} people.')
})

it.each(['{{helped_people}}', '{Helped_People}', '{ helped_people }', '{nothing}', 'helped_people'])('leaves %s as it is', (text) => {
  expect(withFigures(survey(text), [HELPED]).introduction).toBe(text)
})

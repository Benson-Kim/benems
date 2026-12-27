import { describe, expect, it } from 'vitest'
import type { Answer, Question } from '../api/types'
import { aChoice, aDefinition, aText } from '../testRecords'
import { checkAnswer, readAnswers, sameAnswers, serverDay, typedAnswers, withFiles } from './answers'
import { blankQuestion } from './drafts'
import { visibleQuestions } from './logic'

const TODAY = '2026-03-01'
const options = ['a', 'b', 'none'].map((id) => ({ id, label: id }))
const several = { ...blankQuestion('multi_select', 'q'), options, exclusive: ['none'], max_selected: 1 } as Question
const number = { ...blankQuestion('numeric', 'q'), min_value: '-1.5', max_value: '10', scale: 1 } as Question
const grid = { ...blankQuestion('matrix_grid', 'q'), rows: options, columns: options, require_all_rows: true } as Question
const statement = blankQuestion('consent_acknowledgment', 'q')
const past = { ...blankQuestion('date', 'q'), earliest: { on: '2020-01-01', days_from_today: null }, latest: { on: '', days_from_today: 0 } } as Question

describe('an answer', () => {
  it.each<[string, Question, Answer, Answer | null]>([
    ['a known option', aChoice('q'), 'yes', 'yes'],
    ['options in the order of the question', { ...several, max_selected: 2 } as Question, ['b', 'a'], ['a', 'b']],
    ['an option that stands alone', several, ['none'], ['none']],
    ['a number in one way of writing it', number, ' 03 ', '3.0'],
    ['today, where today is the latest', past, TODAY, TODAY],
    ['text without the space around it', aText('q'), '  hello ', 'hello'],
    ['nothing but space', aText('q'), '   ', null],
    ['no rows chosen', grid, { a: '' }, null],
  ])('accepts %s', (_name, question, raw, answer) => {
    expect(checkAnswer(question, raw, TODAY)).toEqual({ answer })
  })

  it.each<[string, Question, Answer]>([
    ['an unknown option', aChoice('q'), 'maybe'],
    ['too many options', several, ['a', 'b']],
    ['an option that stands alone beside another', several, ['a', 'none']],
    ['too many digits', number, '1.25'],
    ['a number out of range', number, '10.1'],
    ['a number written another way', number, '1e1'],
    ['tomorrow, where today is the latest', past, '2026-03-02'],
    ['a day that does not exist', past, '2025-02-30'],
    ['a text that is too long', aText('q', { max_length: 3 }), 'four'],
    ['a grid with a row left out', grid, { a: 'a' }],
    ['a statement that was not accepted', statement, { accepted: false }],
    ['too many files', blankQuestion('evidence_reference', 'q'), ['one', 'two']],
  ])('refuses %s', (_name, question, raw) => {
    expect(checkAnswer(question, raw, TODAY)).toHaveProperty('problem')
  })
})

describe('a set of answers', () => {
  it('leaves out what a change of mind has hidden, but keeps it typed', () => {
    const typed = { first: 'no', follow: 'because' }
    expect(readAnswers(aDefinition(), typed, TODAY).answers).toEqual({ first: 'no' })
    expect(typedAnswers(typed)).toEqual(typed)
  })

  it('asks for every required question that is shown, and for no hidden one', () => {
    const definition = aDefinition([aChoice('first'), aText('follow')])
    expect(readAnswers(definition, {}, TODAY).problems).toEqual({ first: 'Answer this question.' })
    expect(Object.keys(readAnswers(definition, { first: 'yes' }, TODAY).problems)).toEqual(['follow'])
  })

  it('is the same whatever the order of its parts', () => {
    expect(sameAnswers({ a: 'x ', b: { r1: 'o1', r2: 'o2' } }, { b: { r2: 'o2', r1: 'o1' }, a: 'x', c: '' })).toBe(true)
    expect(sameAnswers({ a: 'x' }, { a: 'y' })).toBe(false)
  })

  it('counts a file as an answer when working out what was asked', () => {
    const files = [
      { question_id: 'proof', document_id: 'one' },
      { question_id: 'proof', document_id: 'two' },
    ]
    const definition = {
      ...aDefinition([{ ...blankQuestion('evidence_reference', 'proof'), required: false }, aText('about'), aText('why')]),
      rules: (['about', 'why'] as const).map((question_id) => ({
        question_id,
        when: { op: question_id === 'about' ? ('is_answered' as const) : ('is_not_answered' as const), of: [], question: 'proof', value: '', values: [] },
      })),
    }
    const asked = (attached: typeof files) => visibleQuestions(definition, withFiles({}, attached)).map(({ id }) => id)
    expect(withFiles({}, files)).toEqual({ proof: ['one', 'two'] })
    expect(asked(files)).toEqual(['proof', 'about'])
    expect(asked([])).toEqual(['proof', 'why'])
  })
})

describe('the date answers are checked against', () => {
  it('moves on at midnight, by the days the device counts and not by its date', () => {
    expect(serverDay(TODAY, '2026-03-01', '2026-03-01')).toBe(TODAY)
    expect(serverDay('2026-02-28', '2019-12-31', '2020-01-01')).toBe('2026-03-01')
    expect(checkAnswer(past, '2026-03-02', serverDay(TODAY, '2026-03-01', '2026-03-02'))).toEqual({ answer: '2026-03-02' })
  })
})

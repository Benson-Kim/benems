import { describe, expect, it } from 'vitest'
import { aChoice, aDefinition, aText } from '../testRecords'
import { blankQuestion, comparison, conditionOn, conditionProblem, freeId, groupOf, questionProblem, tidied, withChanged, withCondition, withNew, without } from './drafts'
import { moved } from './steps'
import { QUESTION_KINDS } from './enums'
import { graphOf } from './graph'
import { shapeProblems } from './logic'

const ids = ({ questions }: { questions: { id: string }[] }) => questions.map(({ id }) => id)

describe('editing a survey', () => {
  it('gives a copied question an id of its own', () => {
    const added = withNew(aDefinition(), aChoice('first'))
    expect(new Set(ids(added)).size).toBe(3)
    expect(freeId('q', ['q1', 'q3'])).toBe('q2')
  })

  it('drops the condition of a question with the question', () => {
    expect(without(aDefinition(), 'follow')).toMatchObject({ questions: [{ id: 'first' }], rules: [] })
  })

  it('finds what the loss or move of a question breaks', () => {
    expect(shapeProblems(aDefinition())).toEqual([])
    expect(shapeProblems(without(aDefinition(), 'first'))).not.toEqual([])
    expect(shapeProblems(moved(aDefinition(), 'follow', -1))).not.toEqual([])
  })

  it('stays inside the list when a question is moved past either end', () => {
    const definition = aDefinition()
    expect(moved(definition, 'first', -1)).toBe(definition)
    expect(moved(definition, 'follow', 1)).toBe(definition)
  })

  it('stops naming the bank once the wording differs, but not when only the need to answer does', () => {
    const banked = { ...aChoice('first'), bank_version_id: 'version-1' }
    const definition = aDefinition([banked])
    expect(withChanged(definition, { ...banked, required: false }).questions[0].bank_version_id).toBe('version-1')
    expect(withChanged(definition, { ...banked, label: 'Other' }).questions[0].bank_version_id).toBe('')
  })

  it('asks the server for a new digest when a statement is reworded', () => {
    const statement = { ...blankQuestion('consent_acknowledgment', 'q'), statement_text: 'I agree', statement_sha256: 'digest' }
    const definition = aDefinition([statement as never])
    expect(withChanged(definition, { ...statement, label: 'Consent' } as never).questions[0]).toMatchObject({ statement_sha256: 'digest' })
    expect(withChanged(definition, { ...statement, statement_text: 'I do' } as never).questions[0]).toMatchObject({ statement_sha256: '' })
  })

  it('replaces a condition and takes it away', () => {
    const when = comparison(aChoice('first'), 'neq')
    const changed = withCondition(aDefinition(), 'follow', when)
    expect(conditionOn(changed, 'follow')).toEqual(when)
    expect(changed.rules).toHaveLength(1)
    expect(withCondition(changed, 'follow', null).rules).toEqual([])
  })
})

describe('what is still missing', () => {
  it.each(QUESTION_KINDS)('a blank %s question cannot be kept', (kind) => {
    expect(questionProblem(blankQuestion(kind, 'q1'))).not.toBeNull()
  })

  it('names options that repeat each other', () => {
    expect(questionProblem(aChoice('q', { options: [{ id: 'a', label: 'Yes' }, { id: 'b', label: 'Yes ' }] }))).toBe('Two options have the same text.')
  })

  it('finds an empty comparison inside a group', () => {
    const date = blankQuestion('date', 'day')
    expect(conditionProblem(groupOf('any', [comparison(aChoice('first')), comparison(date)]))).not.toBeNull()
    expect(conditionProblem(comparison(date, 'is_answered'))).toBeNull()
  })

  it('leaves out the empty end of a list being typed', () => {
    expect(tidied(groupOf('all', [{ ...comparison(aChoice('first'), 'in'), values: ['3', ''] }])).of[0].values).toEqual(['3'])
  })
})

describe('the map of a survey', () => {
  const definition = aDefinition([aChoice('first'), aText('follow'), aText('last', { label: 'You wrote {{follow}}' }), aText('apart')])

  it('puts each question after those it reads and tells a decision from a repeated text', () => {
    const { nodes, edges, alone } = graphOf(definition, [])
    expect(nodes.map(({ id, level }) => [id, level])).toEqual([['first', 0], ['follow', 1], ['last', 2]])
    expect(edges).toEqual([{ from: 'first', to: 'follow', decides: true }, { from: 'follow', to: 'last', decides: false }])
    expect(alone).toBe(1)
  })

  it('still draws a question that reads a later one, marked as broken', () => {
    const broken = moved(aDefinition(), 'follow', -1)
    expect(graphOf(broken, shapeProblems(broken)).nodes).toEqual(expect.arrayContaining([expect.objectContaining({ id: 'follow', isBroken: true })]))
  })
})

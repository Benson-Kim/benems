import { describe, expect, it } from 'vitest'
import type { Campaign } from '../api/types'
import { aCampaign, aChoice } from '../testRecords'
import { blankQuestion } from './drafts'
import { answeredOf, privacyOf } from './privacy'
import { inWords } from './spoken'

describe('the privacy badge', () => {
  it.each<[string, Partial<Campaign>, number | undefined]>([
    ['Names kept', { mode: 'identified' }, undefined],
    ['Too few people', { status: 'draft' }, 4],
    ['Small group', { status: 'draft' }, 5],
    ['Anonymous, groups of 5', { status: 'draft' }, 15],
    ['Anonymous, groups of 5', { status: 'draft' }, undefined],
    ['Under 5 answers so far', { submitted_count: '<5' }, undefined],
    ['Under 10 answers so far', { submitted_count: '5-9', min_k_anonymity: 10 }, undefined],
    ['Perhaps too few answers so far', { submitted_count: '5-9', min_k_anonymity: 7 }, undefined],
    ['Anonymous, groups of 5', { submitted_count: '5-9' }, undefined],
    ['Results withheld', { status: 'closed', submitted_count: '4' }, undefined],
    ['Anonymous, groups of 5', { status: 'closed', submitted_count: '12' }, undefined],
  ])('says “%s” for %o', (label, own, audience) => {
    expect(privacyOf(aCampaign(own), audience).label).toBe(label)
  })
})

describe('an answer in words', () => {
  it('uses the texts people saw', () => {
    const grid = { ...blankQuestion('matrix_grid', 'q'), rows: [{ id: 'r1', label: 'Food' }], columns: [{ id: 'o1', label: 'Good' }] }
    expect(inWords(aChoice('q'), 'yes')).toEqual(['Yes'])
    expect(inWords(grid as never, { r1: 'o1' })).toEqual(['Food: Good'])
    expect(inWords(blankQuestion('likert_scale', 'q'), 'na')).toEqual(['Not applicable'])
    expect(inWords(blankQuestion('consent_acknowledgment', 'q'), { accepted: true })).toEqual(['Accepted'])
    expect(inWords(aChoice('q'), undefined)).toEqual([])
  })
})

it('never says that more people answered than were asked', () => {
  expect(answeredOf({ submitted_count: '5-9', eligible_count: 7 })).toBe('5-7 of 7')
  expect(answeredOf({ submitted_count: '5-9', eligible_count: 5 })).toBe('5 of 5')
  expect(answeredOf({ submitted_count: '5-9', eligible_count: 12 })).toBe('5-9 of 12')
  expect(answeredOf({ submitted_count: '<5', eligible_count: 7 })).toBe('<5 of 7')
  expect(answeredOf({ submitted_count: '3', eligible_count: 7 })).toBe('3 of 7')
})

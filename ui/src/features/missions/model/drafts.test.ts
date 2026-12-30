import { expect, it } from 'vitest'
import { overlapOf, rebased } from '@/lib/records/drafts'
import { draftWords } from './drafts'

it('says which dates are replaced when each person changed another end of them', () => {
  const base = { title: 'Eye camp', starts_on: '2026-05-04', ends_on: '2026-05-08' }
  const mine = { ...base, ends_on: '2026-05-09' }
  const theirs = { ...base, starts_on: '2026-05-02' }
  expect(overlapOf(base, mine, theirs, draftWords)).toEqual({ theirs: ['First day'], both: [{ label: 'First day', now: '02 May 2026' }] })
  expect(rebased(base, mine, theirs, draftWords.pairs)).toEqual(mine)
})

it('says the same for the times of a session', () => {
  const base = { objective: '', start_time: '09:00', end_time: '10:00' }
  const theirs = { ...base, objective: 'Meet the families', end_time: '11:00' }
  expect(overlapOf(base, { ...base, start_time: '08:30' }, theirs, draftWords)).toEqual({ theirs: ['Objective', 'Ends'], both: [{ label: 'Ends', now: '11:00' }] })
})

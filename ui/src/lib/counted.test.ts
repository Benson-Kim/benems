import { describe, expect, it } from 'vitest'
import { countText, counted } from './counted'

describe('counted things', () => {
  it('names one thing in the singular and everything else in the plural', () => {
    expect([0, 1, 2].map((n) => countText(n, 'record', 'records'))).toEqual(['0 records', '1 record', '2 records'])
  })

  it('leaves out what there is none of', () => {
    expect([0, 1].map((n) => counted(n, 'record', 'records'))).toEqual([[], ['1 record']])
  })
})

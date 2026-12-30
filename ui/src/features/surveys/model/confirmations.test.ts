import { describe, expect, it } from 'vitest'
import { aCampaign } from '../testRecords'
import { confirmClose, confirmOpen } from './confirmations'

const NEVER = 'its totals would never be shown'

describe('the question before a campaign closes', () => {
  it.each([
    ['4', 5],
    ['<5', 5],
    ['5-9', 10],
  ])('says for %s answers in groups of %i that there are too few', (submitted_count, min_k_anonymity) => {
    expect(confirmClose(aCampaign({ submitted_count, min_k_anonymity })).consequence).toContain(`Fewer than ${min_k_anonymity} people have answered, so ${NEVER}.`)
  })

  it('does not claim it when the range leaves it open', () => {
    const { consequence } = confirmClose(aCampaign({ submitted_count: '5-9', min_k_anonymity: 7 }))
    expect(consequence).toContain(`Fewer than 7 people may have answered. If so, ${NEVER}.`)
    expect(consequence).not.toContain('people have answered, so')
  })

  it.each(['5', '5-9', '12'])('says nothing about it for %s answers in groups of 5', (submitted_count) => {
    expect(confirmClose(aCampaign({ submitted_count, min_k_anonymity: 5 })).consequence).not.toContain(NEVER)
  })
})

describe('the question before a campaign opens', () => {
  it('warns when it reaches fewer people than one group', () => {
    const campaign = aCampaign({ min_k_anonymity: 5 })
    expect(confirmOpen(campaign, 4, '1 May 2026').consequence).toContain('It reaches fewer than 5 people, so its totals will never be shown.')
    expect(confirmOpen(campaign, 5, '1 May 2026').consequence).not.toContain('never be shown')
  })
})

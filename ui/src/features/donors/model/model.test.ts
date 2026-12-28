import { describe, expect, it } from 'vitest'
import type { ConsentingAdult, ConsentInput, ProgrammeInput } from '../api/types'
import { cardInput, cardProblem, consentProblem, donorProblem, endOfDay, policyProblem, programmeProblem } from './validation'

const adult: ConsentingAdult = { beneficiary_id: 'b-1', kh_code: 'KH-1', full_name: 'Zawadi Example', granted_fields: ['first_name'], is_live: true, expires_at: '2099-01-01T00:00:00Z' }
const consent: ConsentInput = { donor_id: 'd-1', policy_id: 'n-1', fields: ['first_name'], cross_border_acknowledged: true, expires_at: endOfDay('2026-05-01'), note: '' }
const programme: ProgrammeInput = { programme_kind: 'fund_pool', programme_id: 'f-1', programme_public_title: 'Fees', currency: 'KES', committed_minor: 100, active_from: '2026-01-01', active_until: null }

describe('a card', () => {
  it('sends only what the adult agreed to', () => {
    const input = cardInput(adult, { display_first_name: ' Zawadi ', programme_stage_label: 'College', approved_narrative: 'A story' })
    expect(input).toEqual({ beneficiary_id: 'b-1', display_first_name: 'Zawadi', programme_stage_label: '', approved_narrative: '' })
    expect(cardProblem(input)).toBeNull()
  })

  it('is refused when nothing agreed to was written', () => {
    expect(cardProblem(cardInput(adult, { display_first_name: ' ', programme_stage_label: 'College', approved_narrative: '' }))).toContain('at least one')
  })
})

describe('a consent', () => {
  it('needs a choice, a last day and the answer about other countries', () => {
    expect(consentProblem(consent)).toBeNull()
    expect(consentProblem({ ...consent, fields: [] })).toContain('at least one')
    expect(consentProblem({ ...consent, expires_at: '' })).toContain('last day')
    expect(consentProblem({ ...consent, cross_border_acknowledged: false })).toContain('another country')
  })

  it('lasts to the end of its last day on the organization’s clock', () => {
    expect(new Date(endOfDay('2026-05-01')).toISOString()).toBe('2026-05-01T20:59:00.000Z')
    expect(endOfDay('')).toBe('')
  })
})

it('says what is missing before anything is sent', () => {
  expect(programmeProblem(programme)).toBeNull()
  expect(programmeProblem({ ...programme, programme_id: '' })).toContain('Choose')
  expect(programmeProblem({ ...programme, committed_minor: 0 })).toContain('amount')
  expect(programmeProblem({ ...programme, active_until: '2025-12-31' })).toContain('end after')
  expect(donorProblem({ display_name: 'A', partner_kind: 'individual', contact_email: null, phone: '', country_code: 'KEN', billing_address: '', notes: '' })).toContain('two letters')
  expect(policyProblem({ code: 'ns 1', label: 'A', dpia_reference_code: 'B', legal_basis_summary: 'C', allowed_fields: ['narrative'] })).toContain('capital letters')
})

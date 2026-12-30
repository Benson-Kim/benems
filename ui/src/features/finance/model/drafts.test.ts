import { describe, expect, it } from 'vitest'
import { aLine, anAllocation, aRecord } from '../testRecords'
import { NO_RESTRICTION } from './budgetGovernance'
import { allocationChanges, allocationInput, allocationValues, changesOf, lineInput, lineNamer, lineValues, minorOf, NO_LINE, poolInput, poolValues, recordChanges, recordInput, recordValues } from './drafts'

describe('a form opened and saved untouched', () => {
  it('changes nothing', () => {
    const { currency, category, description, planned_minor, governance_line_id } = aLine()
    expect(lineInput(lineValues(aLine()))).toEqual({ currency, category, description, planned_minor, governance_line_id })
    expect(changesOf(lineInput(lineValues(aLine())), lineInput(lineValues(aLine())))).toEqual({})
    expect(recordChanges(aRecord(), recordInput(recordValues(aRecord())))).toEqual({})
    expect(allocationChanges(anAllocation(), allocationInput(allocationValues(anAllocation())))).toEqual({})
  })
})

describe('the conditions of a new pool', () => {
  const typed = { ...poolValues(null), code: ' meals ', name: 'Meals', categories: ['MEALS' as const], overhead: '7.5', from: '2027-01-01' }

  it('are sent in hundredths of a percent, with nothing where nothing was typed', () => {
    expect(poolInput({ ...typed, kind: 'DONOR_RESTRICTED_PURPOSE' })).toMatchObject({
      code: 'MEALS',
      restriction: { kind: 'DONOR_RESTRICTED_PURPOSE', allowed_categories: ['MEALS'], max_admin_overhead_bps: 750, available_from: '2027-01-01', expires_on: null },
    })
  })

  it('are left out when the money is unrestricted, whatever was typed first', () => {
    expect(poolInput(typed).restriction).toEqual(NO_RESTRICTION)
  })
})

describe('what an edit sends', () => {
  it('is only what was changed', () => {
    expect(recordChanges(aRecord(), recordInput({ ...recordValues(aRecord()), description: 'Final payment ' }))).toEqual({ description: 'Final payment' })
  })

  it('names the amount whenever the currency changes, even when the figure is the same', () => {
    expect(recordChanges(aRecord(), recordInput({ ...recordValues(aRecord()), currency: 'USD' }))).toEqual({ currency: 'USD', amount_minor: 200000 })
    expect(allocationChanges(anAllocation(), allocationInput({ ...allocationValues(anAllocation()), currency: 'USD' }))).toEqual({ currency: 'USD', amount_minor: 300000 })
  })

  it('repeats the description whenever the recipient changes', () => {
    const changes = allocationChanges(anAllocation(), allocationInput({ ...allocationValues(anAllocation()), studentId: 'student-2' }))
    expect(changes).toMatchObject({ description: 'Second-year fees', recipient: { beneficiary_id: 'student-2' } })
  })

  it('takes income off its budget line', () => {
    expect(recordInput({ ...recordValues(aRecord()), kind: 'INCOME' }).budget_line_id).toBeNull()
  })

  it('carries nothing typed for another kind of recipient', () => {
    const typed = { ...allocationValues(anAllocation()), schoolId: 's1', need: 'Books', count: '40' }
    expect(allocationInput(typed).recipient).toEqual({ kind: 'BENEFICIARY', beneficiary_id: 'student-1', school_id: null, need_label: null, recipient_count: null })
    expect(allocationInput({ ...typed, recipientKind: 'SCHOOL' }).recipient).toEqual({ kind: 'SCHOOL', beneficiary_id: null, school_id: 's1', need_label: null, recipient_count: 40 })
  })
})

it('reads amounts as typed, and turns anything else into a refused zero', () => {
  expect([minorOf('1,250.50'), minorOf(''), minorOf('12.345'), minorOf('-5')]).toEqual([125050, 0, 0, 0])
})

it('names a budget line, an archived one, and none', () => {
  const nameOf = lineNamer([aLine()])
  expect([nameOf('line-1'), nameOf('gone'), nameOf('')]).toEqual(['Bus hire (KES 5,000.00)', 'An archived budget line', NO_LINE])
})

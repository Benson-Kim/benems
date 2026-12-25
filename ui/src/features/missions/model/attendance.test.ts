import { describe, expect, it } from 'vitest'
import { anAttendance } from '../testRecords'
import { attendanceProblem, entriesOf, isOutdated, mark, MAX_ENTRIES } from './attendance'

const row = anAttendance()

describe('attendance waiting to be saved', () => {
  it('holds only what differs from the list', () => {
    const chosen = mark({}, row, 'ATTENDED')
    expect(entriesOf(chosen, [row])).toEqual([{ participation_id: 'person-1', attendance: 'ATTENDED', version: null }])
    expect(entriesOf(mark(chosen, row, 'NOT_RECORDED'), [row])).toEqual([])
    expect(attendanceProblem({}, [row])).toMatch(/Choose/)
  })

  it('has to be chosen again once somebody else has recorded the same person', () => {
    const chosen = mark({}, row, 'ATTENDED')
    const theirs = anAttendance({ attendance: 'ABSENT', version: 1 })
    expect(isOutdated(chosen, theirs)).toBe(true)
    expect(attendanceProblem(chosen, [theirs])).toMatch(/Somebody else/)
    const again = mark(chosen, theirs, 'ATTENDED')
    expect(attendanceProblem(again, [theirs])).toBeNull()
    expect(entriesOf(again, [theirs])[0].version).toBe(1)
  })

  it('needs nothing more when somebody else recorded the same thing', () => {
    const theirs = anAttendance({ attendance: 'ATTENDED', version: 1 })
    expect(isOutdated(mark({}, row, 'ATTENDED'), theirs)).toBe(false)
    expect(entriesOf(mark({}, row, 'ATTENDED'), [theirs])).toEqual([])
  })

  it('stays within what the server takes at once', () => {
    const rows = Array.from({ length: MAX_ENTRIES + 1 }, (_, index) => anAttendance({ participation_id: `p${index}` }))
    const draft = rows.reduce((chosen, one) => mark(chosen, one, 'ATTENDED'), {})
    expect(attendanceProblem(draft, rows)).toMatch(/at most 100/)
  })
})

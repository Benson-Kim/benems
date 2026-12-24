import { describe, expect, it } from 'vitest'
import { aDuty, aMember, aTask } from '../testRecords'
import { TASK_COMMANDS } from './enums'
import {
  canChangeDuty,
  confirmArchiveMember,
  confirmDeleteMember,
  confirmHandover,
  confirmLinkAccount,
  confirmTaskStep,
  confirmUnlinkAccount,
  historyLine,
  linkedTo,
} from './viewModels'
import { needsReason } from './validation'

describe('what a person is told first', () => {
  it('names the work an archived member still holds', () => {
    expect(confirmArchiveMember(aMember({ current_duties: 1, open_tasks: 2 })).consequence).toContain('1 current duty and 2 open tasks')
    expect(confirmArchiveMember(aMember()).consequence).not.toContain('Their')
  })

  it('says what cannot be undone', () => {
    expect(confirmDeleteMember(aMember())).toMatchObject({ permanent: true, consequence: expect.stringContaining('cannot be undone') as string })
    expect(confirmUnlinkAccount(aMember()).permanent).toBe(true)
    expect(confirmTaskStep('CANCEL').permanent).toBe(true)
    expect(confirmHandover(aDuty(), 'Baraka Test', '2026-12-31')).toMatchObject({
      permanent: true,
      consequence: expect.stringMatching(/until 31 Dec 2026.*Baraka Test takes it over on 01 Jan 2027/) as string,
    })
  })

  it('repeats the account id that was typed', () => {
    expect(confirmLinkAccount(aMember(), 'USR-014').consequence).toContain('USR-014')
  })

  it('asks for a reason exactly when one is needed', () => {
    for (const command of TASK_COMMANDS) expect(confirmTaskStep(command).needsReason).toBe(needsReason(command))
  })
})

describe('what a record shows', () => {
  it('offers no change to a duty that was handed over or is not theirs', () => {
    expect(canChangeDuty(aDuty())).toBe(true)
    expect(canChangeDuty(aDuty({ handover_to_member_id: 'member-2' }))).toBe(false)
    expect(canChangeDuty(aDuty({ can_manage: false }))).toBe(false)
  })

  it('names what a task belongs to without a graduate’s id', () => {
    expect(linkedTo(aTask({ session_name: 'Day one' }))).toBe('Retreat, Day one')
    expect(linkedTo(aTask({ event_id: null, event_name: null, graduate_id: 'graduate-7' }))).toBe('A graduate')
    expect(linkedTo(aTask({ event_id: null, event_name: null }))).toBeNull()
  })

  it('tells each kind of history step apart', () => {
    const step = { id: '1', from_state: null, to_state: null, from_owner_name: null, to_owner_name: 'Amani Test', reason: '', actor_name: 'B', occurred_at: '' }
    expect(historyLine({ ...step, kind: 'CREATED' })).toBe('Created for Amani Test')
    expect(historyLine({ ...step, kind: 'ASSIGNED', from_owner_name: 'Baraka Test' })).toBe('Moved from Baraka Test to Amani Test')
    expect(historyLine({ ...step, kind: 'TRANSITION', from_state: 'TODO', to_state: 'DONE' })).toBe('To do to Done')
  })
})

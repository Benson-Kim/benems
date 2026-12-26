import { describe, expect, it } from 'vitest'
import { aDuty, aMember, aTask } from '../testRecords'
import { dutyDraft, memberDraft, taskDraft } from './drafts'
import { accountIdProblem, dutyProblem, handoverProblem, handoverStart, memberProblem, needsReason, reasonProblem, taskProblem } from './validation'

describe('members', () => {
  const member = memberDraft(aMember())
  it.each([
    [{ name: 'Amani' }, /first and last name/],
    [{ name: `Amani ${'a'.repeat(150)}` }, /150 characters/],
    [{ since: '2026-02-30' }, /valid start date/],
    [{ since: '2026-02-02', active_until: '2026-02-01' }, /cannot be before/],
  ])('refuses %j', (change, message) => {
    expect(memberProblem({ ...member, ...change })).toMatch(message)
  })
  it('accepts a complete one', () => expect(memberProblem(member)).toBeNull())
})

describe('duties', () => {
  const duty = dutyDraft(aDuty())
  it.each([
    [{ member_id: '' }, /who holds/],
    [{ scope_type: 'EVENT' as const, scope_id: null }, /the event/],
    [{ scope_type: 'SCHOOL' as const, scope_id: null }, /the school/],
    [{ from_date: '2026-02-02', until_date: '2026-02-01' }, /end before it starts/],
  ])('refuse %j', (change, message) => {
    expect(dutyProblem({ ...duty, ...change })).toMatch(message)
  })

  it('are handed to somebody else, from the day after the last day', () => {
    const held = aDuty({ from_date: '2026-03-01' })
    expect(handoverProblem({ to_member_id: '', until_date: '2026-04-01' }, held)).toMatch(/who takes/)
    expect(handoverProblem({ to_member_id: held.member_id, until_date: '2026-04-01' }, held)).toMatch(/someone other/)
    expect(handoverProblem({ to_member_id: 'member-2', until_date: '' }, held)).toMatch(/last day/)
    expect(handoverProblem({ to_member_id: 'member-2', until_date: '2026-02-28' }, held)).toMatch(/end before it starts/)
    expect(handoverProblem({ to_member_id: 'member-2', until_date: '2026-04-01' }, held)).toBeNull()
    expect(handoverStart('2026-12-31')).toBe('2027-01-01')
  })
})

describe('tasks', () => {
  const task = taskDraft(aTask())
  it.each([
    [{ title: '  ' }, /title/],
    [{ owner_id: '' }, /accountable/],
    [{ collaborator_ids: ['member-1'] }, /already on the task/],
    [{ collaborator_ids: Array.from({ length: 51 }, (_, n) => `m-${n}`) }, /at most 50/],
    [{ event_id: null, required_for_event: true }, /Link an event/],
  ])('refuse %j', (change, message) => {
    expect(taskProblem({ ...task, ...change })).toMatch(message)
  })
  it('name a session when only sessions are open to the person', () => {
    const inEvent = { ...task, event_id: 'event-1', session_id: null }
    expect(taskProblem(inEvent)).toBeNull()
    expect(taskProblem(inEvent, true)).toMatch(/Choose the retreat session/)
    expect(taskProblem({ ...inEvent, session_id: 'session-1' }, true)).toBeNull()
  })
  it('need a reason to be blocked, cancelled or reopened', () => {
    expect((['START', 'BLOCK', 'COMPLETE', 'CANCEL', 'REOPEN'] as const).filter(needsReason)).toEqual(['BLOCK', 'CANCEL', 'REOPEN'])
    expect(reasonProblem(' no ')).toMatch(/at least 3/)
    expect(reasonProblem('Hall is closed')).toBeNull()
  })
})

it('an account id is whole or refused', () => {
  expect(accountIdProblem('0198c0de-1111-4222-8333-444455556666')).toBeNull()
  expect(accountIdProblem('USR-014')).toBeNull()
  for (const wrong of ['', 'amani@example.org', '0198c0de', '../me']) expect(accountIdProblem(wrong)).toMatch(/full account id/)
})

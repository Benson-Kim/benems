import { describe, expect, it } from 'vitest'
import { aDuty, aMember, aTask } from '../testRecords'
import { overlapOf as overlapIn, rebased as rebasedIn } from '@/lib/records/drafts'
import type { DutyInput, TaskInput } from '../api/types'
import { changesOf, draftWords, dutyChanges, dutyDraft, memberDraft, taskDraft } from './drafts'

const overlapOf = <T extends object>(base: T, draft: T, latest: T) => overlapIn(base, draft, latest, draftWords)
const rebased = <T extends object>(base: T, draft: T, latest: T) => rebasedIn(base, draft, latest, draftWords.pairs)

describe('what a save sends', () => {
  it('is only the fields that differ', () => {
    const base = memberDraft(aMember())
    expect(changesOf(base, { ...base, county: 'Nairobi' })).toEqual({ county: 'Nairobi' })
    expect(changesOf(base, { ...base })).toEqual({})
  })

  it('ignores the order things were ticked in', () => {
    const base = { ...taskDraft(aTask()), collaborator_ids: ['a', 'b'] }
    expect(changesOf(base, { ...base, collaborator_ids: ['b', 'a'] })).toEqual({})
    expect(changesOf(base, { ...base, collaborator_ids: ['b'] })).toEqual({ collaborator_ids: ['b'] })
  })

  it('never carries the holder or the kind of an existing duty', () => {
    const base = dutyDraft(aDuty())
    expect(dutyChanges(base, { ...base, member_id: 'member-9', duty: 'PSS', until_date: '2026-12-31' })).toEqual({ until_date: '2026-12-31' })
  })

  it('starts a new member with the roles the page suggests', () => {
    expect(memberDraft(null, ['Case Owner']).volunteer_roles).toEqual(['Case Owner'])
    expect(memberDraft(aMember(), ['Case Owner']).volunteer_roles).toEqual(['Mentor'])
  })
})

describe('when somebody else saved the same record', () => {
  const base = taskDraft(aTask({ title: 'Old title', due_date: null }))

  it('keeps what this person typed on top of the latest', () => {
    const draft = { ...base, title: 'My title' }
    const latest = { ...base, title: 'Their title', due_date: '2026-12-31' }
    expect(rebased(base, draft, latest)).toEqual({ ...latest, title: 'My title' })
    expect(overlapOf(base, draft, latest)).toEqual({ theirs: ['Title', 'Due date'], both: [{ label: 'Title', now: 'Their title' }] })
  })

  it('puts their value in words, but never an id', () => {
    const member = memberDraft(aMember())
    const draft = { ...member, on_leave: true, since: '2024-01-01', volunteer_roles: [], county: 'Meru' }
    const latest = { ...member, since: '2026-02-01', volunteer_roles: ['Tutor' as const], county: '' }
    expect(overlapOf(member, draft, latest).both).toEqual([
      { label: 'County', now: 'Empty' },
      { label: 'Since', now: '01 Feb 2026' },
      { label: 'Volunteer roles', now: 'Tutor' },
    ])
    expect(overlapOf(base, { ...base, owner_id: 'a' }, { ...base, owner_id: 'b' }).both).toEqual([{ label: 'Owner', now: null }])
  })

  it('does not join one person’s event to another’s session', () => {
    const draft = { ...base, event_id: 'event-2', session_id: null }
    const latest = { ...base, event_id: 'event-1', session_id: 'session-of-event-1' }
    expect(rebased(base, draft, latest)).toMatchObject({ event_id: 'event-2', session_id: null })
  })

  it('names what is replaced because it belongs to a field this person changed', () => {
    const atEvent: TaskInput = { ...base, event_id: 'event-1', session_id: null }
    const latest = { ...atEvent, session_id: 'session-1', title: 'Their title' }
    expect(overlapOf(atEvent, { ...atEvent, event_id: 'event-2' }, latest)).toEqual({ theirs: ['Title', 'Retreat session'], both: [{ label: 'Retreat session', now: null }] })

    const duty: DutyInput = { ...dutyDraft(aDuty()), scope_type: 'EVENT', scope_id: 'event-1' }
    const moved = { ...duty, scope_id: 'event-3' }
    expect(overlapOf(duty, { ...duty, scope_type: 'SCHOOL', scope_id: 'event-1' }, moved).both).toEqual([{ label: 'Event or school', now: null }])
  })

  it('does not call this person’s own save somebody else’s', () => {
    const draft = { ...base, title: 'My title' }
    expect(overlapOf(base, draft, { ...draft })).toEqual({ theirs: [], both: [] })
  })
})

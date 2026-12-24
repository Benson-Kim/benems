import { actorHasOrgScope, can, type Actor, type AuthorizationContext } from './permissions'

/**
 * The scope each team action needs, shared by the library (which refuses) and the pages (which
 * hide the button), so a person never sees a button whose action is then refused.
 */
export const rosterContext = (actor: Actor): AuthorizationContext => ({
  requiredScope: { kind: 'ORGANIZATION' },
  grantExpiresAt: actor.grantExpiresAt ?? null,
})

/** A task linked to an event needs that event in scope; a task with no event needs organization scope. */
export const taskContext = (actor: Actor, eventId: string | null | undefined): AuthorizationContext => {
  const id = typeof eventId === 'string' ? eventId.trim() : ''
  return id
    ? { requiredScope: { kind: 'EVENT', eventId: id }, grantExpiresAt: actor.grantExpiresAt ?? null }
    : rosterContext(actor)
}

export const canManageRoster = (actor: Actor) => can(actor, 'team.manage', rosterContext(actor))

export const canDeleteRosterMember = (actor: Actor) => can(actor, 'team.delete', rosterContext(actor))

export const canManageTask = (actor: Actor, eventId: string | null | undefined) => can(actor, 'team.manage', taskContext(actor, eventId))

/** Event ids the actor may file tasks under; everything with organization scope. */
const scopedEventIds = (actor: Actor): ReadonlySet<string> =>
  new Set((actor.scope ?? []).flatMap((s) => (s.kind === 'EVENT' && s.eventId ? [s.eventId] : [])))

/** The events a new or moved task may be linked to by this actor. */
export function taskEventsFor<T extends { id: string }>(actor: Actor, events: readonly T[]): T[] {
  if (actorHasOrgScope(actor)) return [...events]
  const ids = scopedEventIds(actor)
  return events.filter((e) => ids.has(e.id))
}

/** Whether this actor can create at least one task: one with no event, or one in an event they hold. */
export function canCreateTasks(actor: Actor, events: readonly { id: string }[]): boolean {
  if (canManageTask(actor, null)) return true
  return taskEventsFor(actor, events).some((e) => canManageTask(actor, e.id))
}

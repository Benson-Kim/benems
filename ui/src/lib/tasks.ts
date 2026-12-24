import { localTodayIso, partsOfIso } from './dates'
import { UserFacingError } from './errors'
import { activeEvents, eventStore } from './eventStore'
import { queueMessage } from './messages'
import { ConflictError } from './mockStore'
import { taskContext as scopedTaskContext } from './teamAccess'
import { assertAllowed, canAccessSection } from './permissions'
import { signedInUser } from './session'
import { isActive } from './team'
import { currentMembers, teamMemberStore } from './teamMembers'
import { taskStore, type StoredTask, type TaskChange } from './taskStore'
import type { Task, TaskState } from './missionTypes'

export type TaskCommand = 'START' | 'BLOCK' | 'COMPLETE' | 'CANCEL' | 'REOPEN'

interface Move {
  from: readonly TaskState[]
  to: TaskState
  label: string
  needsReason: boolean
}

const moves: Record<TaskCommand, Move> = {
  START: { from: ['TODO', 'BLOCKED'], to: 'IN_PROGRESS', label: 'Start', needsReason: false },
  BLOCK: { from: ['TODO', 'IN_PROGRESS'], to: 'BLOCKED', label: 'Mark blocked', needsReason: true },
  COMPLETE: { from: ['TODO', 'IN_PROGRESS'], to: 'DONE', label: 'Complete', needsReason: false },
  CANCEL: { from: ['TODO', 'IN_PROGRESS', 'BLOCKED'], to: 'CANCELLED', label: 'Cancel task', needsReason: true },
  REOPEN: { from: ['DONE', 'CANCELLED'], to: 'TODO', label: 'Reopen', needsReason: true },
}

const taskCommands = Object.keys(moves) as TaskCommand[]

export const commandsFor = (state: TaskState) => taskCommands.filter((c) => moves[c].from.includes(state))
export const commandLabel = (command: TaskCommand) => moves[command].label
export const needsReason = (command: TaskCommand) => moves[command].needsReason

export const maxTitle = 120
export const maxText = 500

export type TaskInput = Pick<Task, 'title' | 'description' | 'ownerId' | 'collaboratorIds' | 'eventId' | 'due' | 'requiredForEvent'>

export const taskOwnerChoices = (today = localTodayIso()) =>
  currentMembers()
    .filter((m) => isActive(m, today))
    .map((m) => ({ id: m.id, name: m.name }))

export const taskEventChoices = () => activeEvents().map((e) => ({ id: e.id, title: e.title }))

export function taskProblem(input: TaskInput, existing?: Task, today = localTodayIso()): string | null {
  const title = input.title.trim()
  const description = input.description.trim()
  if (!title) return 'Enter a title for the task.'
  if (title.length > maxTitle) return `Keep the title to ${maxTitle} characters or fewer.`
  if (description.length > maxText) return `Keep the description to ${maxText} characters or fewer.`
  if (!input.ownerId) return 'Choose the team member accountable for this task.'
  if (input.ownerId !== existing?.ownerId && !taskOwnerChoices(today).some((m) => m.id === input.ownerId))
    return 'Tasks can only be given to active team members.'
  if (input.collaboratorIds.includes(input.ownerId)) return 'The owner is already on the task; choose other members as collaborators.'
  if (input.collaboratorIds.some((id) => !existing?.collaboratorIds.includes(id) && !taskOwnerChoices(today).some((m) => m.id === id)))
    return 'Collaborators can only be active team members.'
  if (input.eventId && input.eventId !== existing?.eventId && !taskEventChoices().some((e) => e.id === input.eventId))
    return 'Choose an event that still exists.'
  if (input.due && !partsOfIso(input.due)) return 'Enter a valid due date (YYYY-MM-DD).'
  if (input.requiredForEvent && !input.eventId) return 'Link an event before marking the task as required for it.'
  return null
}

export function transitionProblem(state: TaskState, command: TaskCommand, reason: string): string | null {
  if (!Object.prototype.hasOwnProperty.call(moves, command)) return 'Choose a valid task action.'
  const move = moves[command]
  const why = reason.trim()
  if (!move.from.includes(state)) return `A task that is ${state.toLowerCase().replaceAll('_', ' ')} cannot be changed that way.`
  if (move.needsReason && !why) return `Give a reason before you ${move.label.toLowerCase()}.`
  if (why.length > maxText) return `Keep the reason to ${maxText} characters or fewer.`
  return null
}

const change = (kind: TaskChange['kind'], from: string | null, to: string, reason: string | null): TaskChange => ({
  at: new Date().toISOString(),
  actor: signedInUser.name,
  kind,
  from,
  to,
  reason,
})

/** Authorizes against the fetched task before the version check, so a conflict never returns a task out of scope. */
function currentTask(id: string, version: number, authorize: (task: StoredTask) => void) {
  const task = taskStore.get(id)
  if (!task) throw new ConflictError(null)
  authorize(task)
  if (task.version !== version) throw new ConflictError(task)
  return task
}

const assertNoProblem = (problem: string | null) => {
  if (problem) throw new UserFacingError(problem)
}

export const findTask = (id: string) => taskStore.get(id)

const cleanTaskInput = (input: TaskInput): TaskInput => ({
  ...input,
  title: input.title.trim(),
  description: input.description.trim(),
  collaboratorIds: [...new Set(input.collaboratorIds)],
})

/** EVENT scope for a task tied to an event or mission; an organization-wide task needs ORGANIZATION scope. */
const taskContext = (eventId: string | null | undefined) => scopedTaskContext(signedInUser, eventId)

export async function createTask(input: TaskInput) {
  assertAllowed(signedInUser, 'team.manage', taskContext(input.eventId))
  await Promise.all([taskStore.refresh(), teamMemberStore.refresh(), eventStore.refresh()])
  const clean = cleanTaskInput(input)
  assertNoProblem(taskProblem(clean))
  const created = await taskStore.createAsync({
    ...clean,
    graduateId: null,
    completedAt: null,
    state: 'TODO',
    history: [change('CREATED', null, clean.ownerId, null)],
  })
  await queueMessage(created.ownerId, 'task_assigned', created.id)
  return created
}

export async function updateTask(id: string, version: number, input: TaskInput) {
  assertAllowed(signedInUser, 'team.manage', taskContext(input.eventId))
  await Promise.all([taskStore.refreshOne(id), teamMemberStore.refresh(), eventStore.refresh()])
  const task = currentTask(id, version, (t) => assertAllowed(signedInUser, 'team.manage', taskContext(t.eventId)))
  if (task.archivedAt) throw new UserFacingError('This task is archived and cannot be edited.')
  if (task.state === 'DONE' || task.state === 'CANCELLED') {
    throw new UserFacingError('Reopen this task before editing it.')
  }
  const clean = cleanTaskInput(input)
  assertNoProblem(taskProblem(clean, task))
  const reassigned = clean.ownerId !== task.ownerId
  const updated = await taskStore.updateAsync(id, version, {
    ...clean,
    history: reassigned ? [...task.history, change('ASSIGNED', task.ownerId, clean.ownerId, null)] : task.history,
  })
  if (reassigned) await queueMessage(updated.ownerId, 'task_assigned', updated.id)
  return updated
}

function assertCanTransition(task: StoredTask) {
  const member = signedInUser.memberId ? teamMemberStore.get(signedInUser.memberId) : null
  const actorActive = Boolean(member && !member.archivedAt)
  const isParticipant =
    actorActive && (task.ownerId === signedInUser.memberId || task.collaboratorIds.includes(signedInUser.memberId))
  if (isParticipant) {
    // Self transition: bound to the task's owner or a named collaborator, with a live session and grant
    if (!canAccessSection(signedInUser, 'Settings')) {
      throw new UserFacingError('Sign in again to update this task.')
    }
  } else {
    assertAllowed(signedInUser, 'team.manage', taskContext(task.eventId))
  }
}

export async function transitionTask(id: string, version: number, command: TaskCommand, reason: string) {
  await Promise.all([taskStore.refreshOne(id), teamMemberStore.refresh()])
  const task = currentTask(id, version, assertCanTransition)
  if (task.archivedAt) throw new UserFacingError('This task is archived and cannot be changed.')
  const why = reason.trim()
  assertNoProblem(transitionProblem(task.state, command, why))
  const to = moves[command].to
  return taskStore.updateAsync(id, version, {
    state: to,
    completedAt: to === 'DONE' ? new Date().toISOString() : command === 'REOPEN' ? null : task.completedAt,
    history: [...task.history, change('TRANSITION', task.state, to, why || null)],
  })
}

export type { StoredTask, TaskChange }

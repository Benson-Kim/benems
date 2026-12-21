import { todayIso } from './dates'
import { UserFacingError } from './errors'
import { activeEvents } from './eventStore'
import { ConflictError } from './mockStore'
import { signedInUser } from './session'
import { isActive } from './team'
import { currentMembers } from './teamMembers'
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

export const taskOwnerChoices = (today = todayIso()) =>
  currentMembers()
    .filter((m) => isActive(m, today))
    .map((m) => ({ id: m.id, name: m.name }))

export const taskEventChoices = () => activeEvents().map((e) => ({ id: e.id, title: e.title }))

export function taskProblem(input: TaskInput, existing?: Task, today = todayIso()): string | null {
  if (!input.title) return 'Enter a title for the task.'
  if (input.title.length > maxTitle) return `Keep the title to ${maxTitle} characters or fewer.`
  if (input.description.length > maxText) return `Keep the description to ${maxText} characters or fewer.`
  if (!input.ownerId) return 'Choose the team member accountable for this task.'
  if (input.ownerId !== existing?.ownerId && !taskOwnerChoices(today).some((m) => m.id === input.ownerId))
    return 'Tasks can only be given to active team members.'
  if (input.collaboratorIds.includes(input.ownerId)) return 'The owner is already on the task; choose other members as collaborators.'
  if (input.collaboratorIds.some((id) => !existing?.collaboratorIds.includes(id) && !taskOwnerChoices(today).some((m) => m.id === id)))
    return 'Collaborators can only be active team members.'
  if (input.eventId && input.eventId !== existing?.eventId && !taskEventChoices().some((e) => e.id === input.eventId))
    return 'Choose an event that still exists.'
  if (input.requiredForEvent && !input.eventId) return 'Link an event before marking the task as required for it.'
  return null
}

export function transitionProblem(state: TaskState, command: TaskCommand, reason: string): string | null {
  const move = moves[command]
  if (!move.from.includes(state)) return `A task that is ${state.toLowerCase().replaceAll('_', ' ')} cannot be changed that way.`
  if (move.needsReason && !reason) return `Give a reason before you ${move.label.toLowerCase()}.`
  if (reason.length > maxText) return `Keep the reason to ${maxText} characters or fewer.`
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

function currentTask(id: string, version: number) {
  const task = taskStore.get(id)
  if (!task || task.version !== version) throw new ConflictError(task)
  return task
}

const assertNoProblem = (problem: string | null) => {
  if (problem) throw new UserFacingError(problem)
}

export const findTask = (id: string) => taskStore.get(id)

export async function createTask(input: TaskInput) {
  assertNoProblem(taskProblem(input))
  return taskStore.create({
    ...input,
    graduateId: null,
    completedAt: null,
    state: 'TODO',
    history: [change('CREATED', null, input.ownerId, null)],
  })
}

export async function updateTask(id: string, version: number, input: TaskInput) {
  const task = currentTask(id, version)
  assertNoProblem(taskProblem(input, task))
  const reassigned = input.ownerId !== task.ownerId
  return taskStore.update(id, version, {
    ...input,
    history: reassigned ? [...task.history, change('ASSIGNED', task.ownerId, input.ownerId, null)] : task.history,
  })
}

export async function transitionTask(id: string, version: number, command: TaskCommand, reason: string) {
  const task = currentTask(id, version)
  const why = reason.trim()
  assertNoProblem(transitionProblem(task.state, command, why))
  const to = moves[command].to
  return taskStore.update(id, version, {
    state: to,
    completedAt: to === 'DONE' ? new Date().toISOString() : command === 'REOPEN' ? null : task.completedAt,
    history: [...task.history, change('TRANSITION', task.state, to, why || null)],
  })
}

export type { StoredTask, TaskChange }

import { formatDate } from '@/lib/dates'
import type { Duty, Task, TaskHistoryStep, TeamMember } from '../api/types'
import { dutyLabels, dutyScopeLabels, taskStates, type TaskCommand } from './enums'
import { handoverStart, needsReason } from './validation'

/** What a person is told before something happens. */
export interface Confirmation {
  readonly title: string
  readonly consequence: string
  readonly confirm: string
  /** It cannot be undone from here. */
  readonly permanent?: boolean
  readonly needsReason?: boolean
}

// --- Members

export const confirmArchiveMember = (member: TeamMember): Confirmation => {
  const held = [
    member.current_duties > 0 && counted(member.current_duties, 'current duty', 'current duties'),
    member.open_tasks > 0 && counted(member.open_tasks, 'open task', 'open tasks'),
  ].filter(Boolean)
  return {
    title: `Archive ${member.name}?`,
    consequence:
      `${member.name} leaves the current list and can be given no new duties or tasks.` +
      (held.length ? ` Their ${held.join(' and ')} stay in their name until you hand them over.` : '') +
      ' You can restore them later.',
    confirm: 'Archive',
    needsReason: true,
  }
}

export const confirmRestoreMember = (member: TeamMember): Confirmation => ({
  title: `Restore ${member.name}?`,
  consequence: `${member.name} returns to the current list and can be given duties and tasks again.`,
  confirm: 'Restore',
})

export const confirmDeleteMember = (member: TeamMember): Confirmation => ({
  title: `Delete ${member.name} for good?`,
  consequence: 'This removes the record and cannot be undone. Someone who ever held a duty or a task stays on the archived list instead.',
  confirm: 'Delete for good',
  permanent: true,
})

export const confirmLinkAccount = (member: TeamMember, userId: string): Confirmation => ({
  title: `Link an account to ${member.name}?`,
  consequence: `Whoever signs in with account ${userId} will act as ${member.name}: they see and can move on the tasks given to ${member.name}. Check that the id belongs to them: once duties or tasks name ${member.name}, no other account can be linked.`,
  confirm: 'Link account',
})

export const confirmUnlinkAccount = (member: TeamMember): Confirmation => ({
  title: `Unlink ${member.name}’s account?`,
  consequence: `The account keeps its own access, but whoever signs in with it no longer acts as ${member.name} or sees tasks for that reason alone. If duties or tasks already name ${member.name}, only this account can be linked again.`,
  confirm: 'Unlink account',
  permanent: true,
})

// --- Duties

export const placeOf = (duty: Pick<Duty, 'scope_type' | 'scope_name'>) => duty.scope_name ?? dutyScopeLabels[duty.scope_type]

export const canChangeDuty = (duty: Duty) => duty.can_manage && duty.handover_to_member_id === null

export const confirmHandover = (duty: Duty, nextName: string, untilDate: string): Confirmation => ({
  title: `Hand over to ${nextName}?`,
  consequence:
    `${duty.member_name} holds ${dutyLabels[duty.duty]} (${placeOf(duty)}) until ${formatDate(untilDate)}, and ${nextName} ` +
    `takes it over on ${formatDate(handoverStart(untilDate))}. A duty that was handed over can no longer be changed.`,
  confirm: 'Hand over',
  permanent: true,
})

// --- Tasks

const commandConsequences: Record<TaskCommand, string> = {
  START: 'The task moves to in progress.',
  BLOCK: 'The task shows as blocked, with your reason in its history, until someone starts it again.',
  COMPLETE: 'The task is marked as done and leaves the open list. Only a coordinator can reopen it.',
  CANCEL: 'The task is dropped and leaves the open list, with your reason in its history. Only a coordinator can reopen it.',
  REOPEN: 'The task goes back to the start as “To do” and counts as open again, with your reason in its history.',
}
const commandTitles: Record<TaskCommand, [title: string, confirm: string]> = {
  START: ['Start this task?', 'Start'],
  BLOCK: ['Mark this task as blocked?', 'Mark blocked'],
  COMPLETE: ['Complete this task?', 'Complete'],
  CANCEL: ['Cancel this task?', 'Cancel the task'],
  REOPEN: ['Reopen this task?', 'Reopen'],
}

export const confirmTaskStep = (command: TaskCommand): Confirmation => ({
  title: commandTitles[command][0],
  consequence: commandConsequences[command],
  confirm: commandTitles[command][1],
  permanent: command === 'CANCEL',
  needsReason: needsReason(command),
})

export const confirmArchiveTask = (task: Task): Confirmation => ({
  title: 'Archive this task?',
  consequence: `“${task.title}” leaves the current list and its figures, and cannot be changed until it is restored.`,
  confirm: 'Archive',
  needsReason: true,
})

export const confirmRestoreTask = (task: Task): Confirmation => ({
  title: 'Restore this task?',
  consequence: `“${task.title}” returns to the current list as ${taskStates[task.state].label.toLowerCase()}.`,
  confirm: 'Restore',
})

export const historyLine = (step: TaskHistoryStep): string => {
  if (step.kind === 'CREATED') return `Created for ${step.to_owner_name ?? 'someone'}`
  if (step.kind === 'ASSIGNED') return `Moved from ${step.from_owner_name ?? 'someone'} to ${step.to_owner_name ?? 'someone'}`
  const label = (state: TaskHistoryStep['from_state']) => (state ? taskStates[state].label : 'Unknown')
  return `${label(step.from_state)} to ${label(step.to_state)}`
}

export const linkedTo = (task: Task): string | null => {
  if (task.event_name) return task.session_name ? `${task.event_name}, ${task.session_name}` : task.event_name
  return task.graduate_id ? 'A graduate' : null
}

export const counted = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

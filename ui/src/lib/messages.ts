import { beneficiaryStore } from './beneficiaryList'
import { isServerApiMode } from './apiMode'
import { UserFacingError } from './errors'
import { ownGraduateIdOf } from '@/features/portal/ownGraduate'
import { assertAllowed, can, canAccessSection } from './permissions'
import { assertPortalGraduateWrite, canPreviewGraduate, isPortalGraduate } from './portal'
import { signedInUser } from './session'
import { teamMemberStore } from './teamMembers'
import { loadedOnDemand } from './serverRecords'
import { createMockStore, type StoredRecord } from './mockStore'
import { applySort, type SortState, type SortValue } from './sort'

export const messageTemplates = {
  application_submitted: { topic: 'Scholarships', text: 'A scholarship application was submitted for review.', path: '/scholarships' },
  review_assigned: { topic: 'Scholarships', text: 'You were asked to review a scholarship application.', path: '/scholarships' },
  decision_ready: { topic: 'Scholarships', text: 'A scholarship application is ready for a decision.', path: '/scholarships' },
  application_update: { topic: 'Scholarships', text: 'Your scholarship application has an update.', path: '/my/apply' },
  award_changed: { topic: 'Scholarships', text: 'Your scholarship award changed.', path: '/my/awards' },
  task_assigned: { topic: 'Tasks', text: 'A task was assigned to you.', path: '/team' },
  task_due: { topic: 'Tasks', text: 'A task you own is due soon.', path: '/team' },
  event_updated: { topic: 'Events', text: 'An event you are on was updated.', path: '/events' },
  survey_open: { topic: 'Surveys', text: 'A survey is open for you.', path: '/my/surveys' },
} as const

export type MessageTemplate = keyof typeof messageTemplates

export interface StoredMessage extends StoredRecord {
  recipientId: string
  template: MessageTemplate
  recordId: string
  sentAt: string
  readAt: string | null
}

export interface MessageRow {
  id: string
  version: number
  topic: string
  text: string
  path: string
  recordId: string
  sentAt: string
  read: boolean
  archived: boolean
}

export type MessageView = 'inbox' | 'archived'

const seeded: [MessageTemplate, string, string, boolean][] = [
  ['review_assigned', 'APP-25-004', '2026-11-16T07:40:00Z', false],
  ['decision_ready', 'APP-25-002', '2026-11-15T15:10:00Z', false],
  ['task_assigned', 'TSK-014', '2026-11-15T09:05:00Z', false],
  ['event_updated', 'EVT-007', '2026-11-14T12:30:00Z', true],
  ['application_submitted', 'APP-25-006', '2026-11-13T10:00:00Z', true],
  ['task_due', 'TSK-009', '2026-11-12T06:00:00Z', true],
  ['review_assigned', 'APP-25-001', '2026-11-11T08:20:00Z', true],
  ['event_updated', 'EVT-004', '2026-11-10T16:45:00Z', true],
  ['task_assigned', 'TSK-011', '2026-11-09T11:15:00Z', true],
  ['application_submitted', 'APP-25-003', '2026-11-08T09:40:00Z', true],
  ['task_due', 'TSK-006', '2026-11-07T06:00:00Z', true],
  ['decision_ready', 'APP-25-005', '2026-11-06T14:00:00Z', true],
]

const seed = (): StoredMessage[] =>
  seeded.map(([template, recordId, sentAt, read], i) => ({
    id: `MSG-${String(i + 1).padStart(4, '0')}`,
    version: 1,
    archivedAt: null,
    recipientId: 'VOL-001',
    template,
    recordId,
    sentAt,
    readAt: read ? sentAt : null,
  }))

const store = createMockStore<StoredMessage>({
  key: 'messages',
  revision: 1,
  seed: seed(),
  serverStore: loadedOnDemand<StoredMessage>(),
  nextId: (taken) => {
    let highest = 0
    for (const t of taken) {
      const n = Number(t.slice(4))
      if (Number.isFinite(n) && n > highest) highest = n
    }
    return `MSG-${String(highest + 1).padStart(4, '0')}`
  },
})

const toRow = (m: StoredMessage): MessageRow => ({
  id: m.id,
  version: m.version,
  ...messageTemplates[m.template],
  recordId: m.recordId,
  sentAt: m.sentAt,
  read: m.readAt !== null,
  archived: m.archivedAt !== null,
})

function assertRecipientAccess(recipientId: string): string {
  const target = recipientId.trim()
  if (!target) throw new UserFacingError('No inbox is linked to this account.')
  if (target === signedInUser.memberId) return target
  const ownGraduateId = ownGraduateIdOf(signedInUser.memberId)
  if (ownGraduateId && target === ownGraduateId && isPortalGraduate(ownGraduateId)) return target
  if (canPreviewGraduate(target)) return target
  throw new UserFacingError('You can only access your own inbox.')
}

/**
 * Inbox writes (read state, archive, restore, delete): a staff member's own inbox, or a graduate's
 * inbox by that graduate only. Staff previewing a graduate portal can read the inbox but not change it.
 */
function assertRecipientWrite(recipientId: string): string {
  const target = assertRecipientAccess(recipientId)
  if (signedInUser.memberId && target === signedInUser.memberId) {
    if (!canAccessSection(signedInUser, 'Settings')) throw new UserFacingError('Sign in again to manage your inbox.')
    return target
  }
  assertPortalGraduateWrite(target, 'portal.message.manage')
  return target
}

const ownMessage = (recipientId: string, id: string) => {
  const target = assertRecipientAccess(recipientId)
  const message = store.get(id)
  if (!message || message.recipientId !== target) throw new UserFacingError('This message is not in your inbox.')
  return message
}

export const hydrateMessages = () => store.hydrate()

/** Null against the real server, which decides itself who hears about a change. */
export async function queueMessage(recipientId: string, template: MessageTemplate, recordId: string, sentAt = new Date().toISOString()): Promise<MessageRow | null> {
  if (isServerApiMode) return null
  const targetRecipient = recipientId.trim()
  const targetRecord = recordId.trim()
  if (!targetRecipient || !targetRecord) {
    throw new UserFacingError('A recipient and record reference are required to send a notification.')
  }
  if (!Object.prototype.hasOwnProperty.call(messageTemplates, template)) {
    throw new UserFacingError('Choose a valid notification template.')
  }
  const ownGraduateId = ownGraduateIdOf(signedInUser.memberId)
  const isSelf = targetRecipient === signedInUser.memberId || Boolean(ownGraduateId && targetRecipient === ownGraduateId && isPortalGraduate(ownGraduateId))
  const isGraduateSubmission =
    template === 'application_submitted' &&
    targetRecipient === 'VOL-001' &&
    (signedInUser.role === 'Graduate' || signedInUser.role === 'Selected graduate facilitator')
  const live = { grantExpiresAt: signedInUser.grantExpiresAt }
  const hasWorkflowPerm = (['team.manage', 'scholarship.recommend', 'scholarship.decide', 'event.edit', 'beneficiary.edit'] as const).some((action) =>
    can(signedInUser, action, live),
  )
  if (!isSelf && !isGraduateSubmission && !hasWorkflowPerm) {
    throw new UserFacingError('You do not have permission to send this notification.')
  }
  // A notice goes only to someone with an inbox here: an active team member or a portal graduate
  const recipient = teamMemberStore.get(targetRecipient)
  if (!isSelf && !(recipient && !recipient.archivedAt) && !isPortalGraduate(targetRecipient)) {
    throw new UserFacingError('This notification has no recipient with an inbox.')
  }
  if (isGraduateSubmission) {
    assertAllowed(signedInUser, 'portal.message.manage', {
      ownerMemberId: signedInUser.memberId,
      grantExpiresAt: signedInUser.grantExpiresAt,
    })
  } else if (isSelf && !hasWorkflowPerm) {
    assertRecipientWrite(targetRecipient)
  }
  return toRow(await store.createAsync({ recipientId: targetRecipient, template, recordId: targetRecord, sentAt, readAt: null }))
}

/** The columns the inbox can be sorted by, keyed as the table's sortKey */
const messageSortValues: Record<string, ((m: StoredMessage) => SortValue) | undefined> = {
  notice: (m) => messageTemplates[m.template].topic,
  reference: (m) => m.recordId,
  sent: (m) => m.sentAt,
}

/** The stores take no signal, so an abort is honoured before the read and again before the result is used. */
function throwIfAborted(signal: AbortSignal | undefined) {
  if (signal?.aborted) throw new DOMException('The inbox request was cancelled.', 'AbortError')
}

export async function fetchMessages(query: {
  recipientId: string
  view: MessageView
  page: number
  pageSize: number
  /** the whole list is ordered before it is paged */
  sort?: SortState | null
}, signal?: AbortSignal) {
  throwIfAborted(signal)
  if (isServerApiMode) return { rows: [], total: 0, unread: 0 }
  const target = assertRecipientAccess(query.recipientId)
  await Promise.all([store.refresh(), beneficiaryStore.refresh(), teamMemberStore.refresh()])
  throwIfAborted(signal)
  assertRecipientAccess(target)
  const mine = store.list().filter((m) => m.recipientId === target)
  const shown = mine
    .filter((m) => (m.archivedAt !== null) === (query.view === 'archived'))
    .sort((a, b) => b.sentAt.localeCompare(a.sentAt))
  const ordered = applySort(shown, query.sort, messageSortValues)
  const pageSize = Math.max(1, Math.floor(query.pageSize) || 1)
  const page = Math.max(1, Math.floor(query.page) || 1)
  const start = (page - 1) * pageSize
  return {
    rows: ordered.slice(start, start + pageSize).map(toRow),
    total: shown.length,
    unread: mine.filter((m) => m.archivedAt === null && m.readAt === null).length,
  }
}

export async function markMessageRead(recipientId: string, id: string, version: number, read: boolean) {
  const target = assertRecipientWrite(recipientId)
  await Promise.all([store.refreshOne(id), beneficiaryStore.refresh(), teamMemberStore.refresh()])
  assertRecipientWrite(target)
  if (ownMessage(target, id).archivedAt) {
    throw new UserFacingError('Restore this message before changing its read state.')
  }
  return toRow(await store.updateAsync(id, version, { readAt: read ? new Date().toISOString() : null }))
}

export async function archiveMessage(recipientId: string, id: string, version: number) {
  const target = assertRecipientWrite(recipientId)
  await Promise.all([store.refreshOne(id), beneficiaryStore.refresh(), teamMemberStore.refresh()])
  assertRecipientWrite(target)
  ownMessage(target, id)
  return toRow(await store.archiveAsync(id, version, 'Archived from inbox'))
}

export async function restoreMessage(recipientId: string, id: string, version: number) {
  const target = assertRecipientWrite(recipientId)
  await Promise.all([store.refreshOne(id), beneficiaryStore.refresh(), teamMemberStore.refresh()])
  assertRecipientWrite(target)
  ownMessage(target, id)
  return toRow(await store.restoreAsync(id, version))
}

export async function deleteMessage(recipientId: string, id: string, version: number) {
  const target = assertRecipientWrite(recipientId)
  await Promise.all([store.refreshOne(id), beneficiaryStore.refresh(), teamMemberStore.refresh()])
  assertRecipientWrite(target)
  if (!ownMessage(target, id).archivedAt) throw new UserFacingError('Archive this message before deleting it.')
  await store.removeAsync(id, version)
}

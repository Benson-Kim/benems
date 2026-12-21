import { UserFacingError } from './errors'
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
  nextId: (taken) => `MSG-${String(Math.max(0, ...[...taken].map((t) => Number(t.slice(4)) || 0)) + 1).padStart(4, '0')}`,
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

const ownMessage = (recipientId: string, id: string) => {
  const message = store.get(id)
  if (!message || message.recipientId !== recipientId) throw new UserFacingError('This message is not in your inbox.')
  return message
}

export function queueMessage(recipientId: string, template: MessageTemplate, recordId: string, sentAt = new Date().toISOString()) {
  return toRow(store.create({ recipientId, template, recordId, sentAt, readAt: null }))
}

/** The columns the inbox can be sorted by, keyed as the table's sortKey */
const messageSortValues: Record<string, ((m: StoredMessage) => SortValue) | undefined> = {
  notice: (m) => messageTemplates[m.template].topic,
  reference: (m) => m.recordId,
  sent: (m) => m.sentAt,
}

export async function fetchMessages(query: {
  recipientId: string
  view: MessageView
  page: number
  pageSize: number
  /** the whole list is ordered before it is paged */
  sort?: SortState | null
}) {
  const mine = store.list().filter((m) => m.recipientId === query.recipientId)
  const shown = mine
    .filter((m) => (m.archivedAt !== null) === (query.view === 'archived'))
    .sort((a, b) => b.sentAt.localeCompare(a.sentAt))
  const ordered = applySort(shown, query.sort, messageSortValues)
  const start = (query.page - 1) * query.pageSize
  return {
    rows: ordered.slice(start, start + query.pageSize).map(toRow),
    total: shown.length,
    unread: mine.filter((m) => m.archivedAt === null && m.readAt === null).length,
  }
}

export async function markMessageRead(recipientId: string, id: string, version: number, read: boolean) {
  ownMessage(recipientId, id)
  return toRow(store.update(id, version, { readAt: read ? new Date().toISOString() : null }))
}

export async function archiveMessage(recipientId: string, id: string, version: number) {
  ownMessage(recipientId, id)
  return toRow(store.archive(id, version, 'Archived from inbox'))
}

export async function restoreMessage(recipientId: string, id: string, version: number) {
  ownMessage(recipientId, id)
  return toRow(store.restore(id, version))
}

export async function deleteMessage(recipientId: string, id: string, version: number) {
  if (!ownMessage(recipientId, id).archivedAt) throw new UserFacingError('Archive this message before deleting it.')
  store.remove(id, version)
}

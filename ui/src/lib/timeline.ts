import { refreshAllStores } from './mockStore'
import {
  listMergeRequests,
  listProfileActivities,
  listQueuedMessages,
  listSupportCases,
} from './beneficiaryProfileStore'
import { fetchBeneficiaryEngagement, type EngagementRow } from './engagement'
import { fetchStatusHistory, type StatusChange } from './statusHistory'
import type { BeneficiarySummary } from './beneficiaryList'
import { canAccessSection } from './permissions'
import { signedInUser } from './session'

export interface ProfileActivityEvent {
  title: string
  actor: string
  detail?: string
}

export type TimelineEvent =
  | { kind: 'status'; id: string; date: string; change: StatusChange }
  | { kind: 'engagement'; id: string; date: string; engagement: EngagementRow }
  | { kind: 'activity'; id: string; date: string; activity: ProfileActivityEvent }

const sameDayOrder: Record<TimelineEvent['kind'], number> = { status: 0, activity: 1, engagement: 2 }

export async function fetchBeneficiaryTimeline(beneficiary: BeneficiarySummary): Promise<TimelineEvent[]> {
  if (!canAccessSection(signedInUser, 'Beneficiaries')) return []
  await refreshAllStores()
  const [engagement, statusChanges] = await Promise.all([
    fetchBeneficiaryEngagement(beneficiary),
    fetchStatusHistory(beneficiary.id),
  ])

  const supportEvents: TimelineEvent[] = listSupportCases(beneficiary.id).map((s) => ({
    kind: 'activity',
    id: s.id,
    date: s.createdAt,
    activity: {
      title: `Support case opened (${s.caseType})`,
      actor: s.createdBy,
      detail: s.description || undefined,
    },
  }))

  const messageEvents: TimelineEvent[] = listQueuedMessages(beneficiary.id).map((m) => ({
    kind: 'activity',
    id: m.id,
    date: m.sentAt,
    activity: {
      title: m.channel === 'email' ? `Email queued: ${m.subject}` : 'SMS queued',
      actor: m.sentBy,
      detail: m.body,
    },
  }))

  const mergeEvents: TimelineEvent[] = listMergeRequests(beneficiary.id).map((r) => ({
    kind: 'activity',
    id: r.id,
    date: r.requestedAt,
    activity: {
      title: `Duplicate merge requested with ${r.duplicateId}`,
      actor: r.requestedBy,
      detail: r.reason,
    },
  }))

  const profileEvents: TimelineEvent[] = listProfileActivities(beneficiary.id).map((a) => ({
    kind: 'activity',
    id: a.id,
    date: a.date,
    activity: {
      title: a.title,
      actor: a.actor,
      detail: a.detail,
    },
  }))

  const events: TimelineEvent[] = [
    ...statusChanges.map((change) => ({ kind: 'status' as const, id: change.id, date: change.date, change })),
    ...engagement.rows.map((row) => ({ kind: 'engagement' as const, id: row.id, date: row.date, engagement: row })),
    ...supportEvents,
    ...messageEvents,
    ...mergeEvents,
    ...profileEvents,
  ]
  return events.sort((a, b) => b.date.localeCompare(a.date) || sameDayOrder[a.kind] - sameDayOrder[b.kind])
}

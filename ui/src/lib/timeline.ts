import { fetchBeneficiaryEngagement, type EngagementRow } from './engagement'
import { fetchStatusHistory, type StatusChange } from './statusHistory'
import type { BeneficiarySummary } from './beneficiaryList'

export type TimelineEvent =
  | { kind: 'status'; id: string; date: string; change: StatusChange }
  | { kind: 'engagement'; id: string; date: string; engagement: EngagementRow }

const sameDayOrder: Record<TimelineEvent['kind'], number> = { status: 0, engagement: 1 }

export async function fetchBeneficiaryTimeline(beneficiary: BeneficiarySummary): Promise<TimelineEvent[]> {
  const [engagement, statusChanges] = await Promise.all([
    fetchBeneficiaryEngagement(beneficiary),
    fetchStatusHistory(beneficiary.id),
  ])
  const events: TimelineEvent[] = [
    ...statusChanges.map((change) => ({ kind: 'status' as const, id: change.id, date: change.date, change })),
    ...engagement.rows.map((row) => ({ kind: 'engagement' as const, id: row.id, date: row.date, engagement: row })),
  ]
  return events.sort((a, b) => b.date.localeCompare(a.date) || sameDayOrder[a.kind] - sameDayOrder[b.kind])
}

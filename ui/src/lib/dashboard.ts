import { refreshAllStores } from './mockStore'
import { assertCanReadVia, canReadVia, readableRows } from './authContext'
import { beneficiaryStatuses, type BeneficiaryStatus } from './beneficiaryStatus'
import { currentBeneficiaries, type BeneficiarySummary } from './beneficiaryList'
import { listAllRecentActivities } from './beneficiaryProfileStore'
import { formatDate, isoOfDisplay } from './dates'
import { listRecordedStatusChanges } from './statusHistory'

export interface CountItem {
  label: string
  count: number
}

export interface ActivityItem {
  id: string
  beneficiaryId: string
  beneficiaryName: string
  action: string
  actor: string
  dateIso: string
  when: string
}

export interface FollowUps {
  /** The first few, longest since their last contact first. */
  rows: BeneficiarySummary[]
  total: number
  byStatus: { status: BeneficiaryStatus; count: number }[]
}

export interface DashboardSummary {
  total: number
  active: number
  needsFollowUp: number
  awaitingPlacement: number
  byStatus: CountItem[]
  byCaseOwner: CountItem[]
  followUps: FollowUps
  recentActivity: ActivityItem[]
}

const followUpStatuses: readonly BeneficiaryStatus[] = ['Needs Follow-up', 'On Hold']
const followUpLimit = 5
const activityLimit = 8
const noOwnerLabel = 'No case owner'

const seededActivity: readonly Omit<ActivityItem, 'when'>[] = [
  { id: 'act-1', beneficiaryId: 'BEN-2025-000158', beneficiaryName: 'Esther Wanjala', action: 'Home visit recorded', actor: 'Samuel Kiptoo', dateIso: '2025-04-21' },
  { id: 'act-2', beneficiaryId: 'BEN-2025-000124', beneficiaryName: 'Mercy Achieng', action: 'Term 1 report card uploaded', actor: 'Daniel Otieno', dateIso: '2025-04-22' },
  { id: 'act-3', beneficiaryId: 'BEN-2024-000110', beneficiaryName: 'Ann Chebet', action: 'School fees receipt added', actor: 'Samuel Kiptoo', dateIso: '2025-04-19' },
  { id: 'act-4', beneficiaryId: 'BEN-2025-000123', beneficiaryName: 'John Kamau', action: 'Teacher observation added', actor: 'Grace Wanjiku', dateIso: '2025-04-18' },
  { id: 'act-5', beneficiaryId: 'BEN-2025-000131', beneficiaryName: 'Brian Mutua', action: 'Status changed to Needs Follow-up', actor: 'Grace Wanjiku', dateIso: '2025-03-02' },
]

function countBy(values: string[]): CountItem[] {
  const counts = new Map<string, number>()
  for (const value of values) counts.set(value, (counts.get(value) ?? 0) + 1)
  return [...counts].map(([label, count]) => ({ label, count })).sort((a, b) => b.count - a.count)
}

function countByOwner(beneficiaries: readonly BeneficiarySummary[]): CountItem[] {
  const owned = beneficiaries.map((b) => b.caseOwner).filter(Boolean)
  const withoutOwner = beneficiaries.length - owned.length
  return [...countBy(owned), ...(withoutOwner > 0 ? [{ label: noOwnerLabel, count: withoutOwner }] : [])]
}

/** Sorts before every real date, so people nobody has reached yet come first. */
const lastContactIso = (b: BeneficiarySummary) => isoOfDisplay(b.lastContact) ?? ''

function followUpsAmong(beneficiaries: readonly BeneficiarySummary[]): FollowUps {
  const waiting = beneficiaries.filter((b) => followUpStatuses.includes(b.status))
  return {
    rows: waiting.toSorted((a, b) => lastContactIso(a).localeCompare(lastContactIso(b))).slice(0, followUpLimit),
    total: waiting.length,
    byStatus: followUpStatuses
      .map((status) => ({ status, count: waiting.filter((b) => b.status === status).length }))
      .filter((item) => item.count > 0),
  }
}

function recentActivityAmong(beneficiaries: readonly BeneficiarySummary[]): ActivityItem[] {
  const names = new Map(beneficiaries.map((b) => [b.id, b.name]))
  const statusChanges = listRecordedStatusChanges().map(({ beneficiaryId, change }) => ({
    id: change.id,
    beneficiaryId,
    beneficiaryName: names.get(beneficiaryId) ?? '',
    action: `Status changed to ${change.to}`,
    actor: change.staff,
    dateIso: change.date,
  }))
  return [...statusChanges, ...listAllRecentActivities(), ...seededActivity]
    .filter((a) => names.has(a.beneficiaryId))
    .sort((a, b) => b.dateIso.localeCompare(a.dateIso))
    .slice(0, activityLimit)
    .map(({ id, beneficiaryId, beneficiaryName, action, actor, dateIso }) => ({
      id,
      beneficiaryId,
      beneficiaryName,
      action,
      actor,
      dateIso,
      when: formatDate(dateIso),
    }))
}

/** Counts only schools in scope. Null for staff who may not read beneficiaries: a zero would read as a real count. */
export async function fetchDashboardSummary(): Promise<DashboardSummary | null> {
  assertCanReadVia(['Dashboard'])
  if (!canReadVia(['Beneficiaries'])) return null
  await refreshAllStores()
  const beneficiaries = readableRows(['Beneficiaries'], currentBeneficiaries(), (b) => b.school)
  const countStatus = (status: BeneficiaryStatus) => beneficiaries.filter((b) => b.status === status).length
  return {
    total: beneficiaries.length,
    active: countStatus('Active'),
    needsFollowUp: countStatus('Needs Follow-up'),
    awaitingPlacement: countStatus('Awaiting Placement'),
    byStatus: beneficiaryStatuses
      .map((status) => ({ label: status, count: countStatus(status) }))
      .filter((item) => item.count > 0),
    byCaseOwner: countByOwner(beneficiaries),
    followUps: followUpsAmong(beneficiaries),
    recentActivity: recentActivityAmong(beneficiaries),
  }
}

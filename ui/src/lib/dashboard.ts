import { refreshAllStores } from './mockStore'
import { assertCanReadVia, canReadVia, readableRows, schoolIsReadable } from './authContext'
import { beneficiaryStatuses, type BeneficiaryStatus } from './beneficiaryStatus'
import { beneficiaryStore, currentBeneficiaries, type BeneficiarySummary } from './beneficiaryList'
import { listAllRecentActivities } from './beneficiaryProfileStore'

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
  when: string
}

export interface DashboardSummary {
  total: number
  active: number
  needsFollowUp: number
  awaitingPlacement: number
  byStatus: CountItem[]
  byCaseOwner: CountItem[]
  followUps: BeneficiarySummary[]
  recentActivity: ActivityItem[]
}

const followUpStatuses: readonly BeneficiaryStatus[] = ['Needs Follow-up', 'On Hold']
const followUpLimit = 5

const recentActivity: ActivityItem[] = [
  { id: 'act-1', beneficiaryId: 'BEN-2025-000158', beneficiaryName: 'Esther Wanjala', action: 'Home visit recorded', actor: 'Samuel Kiptoo', when: '21 Apr 2025' },
  { id: 'act-2', beneficiaryId: 'BEN-2025-000124', beneficiaryName: 'Mercy Achieng', action: 'Term 1 report card uploaded', actor: 'Daniel Otieno', when: '22 Apr 2025' },
  { id: 'act-3', beneficiaryId: 'BEN-2024-000110', beneficiaryName: 'Ann Chebet', action: 'School fees receipt added', actor: 'Samuel Kiptoo', when: '19 Apr 2025' },
  { id: 'act-4', beneficiaryId: 'BEN-2025-000123', beneficiaryName: 'John Kamau', action: 'Teacher observation added', actor: 'Grace Wanjiku', when: '18 Apr 2025' },
  { id: 'act-5', beneficiaryId: 'BEN-2025-000131', beneficiaryName: 'Brian Mutua', action: 'Status changed to Needs Follow-up', actor: 'Grace Wanjiku', when: '02 Mar 2025' },
]

function countBy(values: string[]): CountItem[] {
  const counts = new Map<string, number>()
  for (const value of values) counts.set(value, (counts.get(value) ?? 0) + 1)
  return [...counts].map(([label, count]) => ({ label, count })).sort((a, b) => b.count - a.count)
}

/** Beneficiary metrics need Beneficiaries access and count only schools in scope; other staff see a zeroed summary. */
export async function fetchDashboardSummary(): Promise<DashboardSummary> {
  assertCanReadVia(['Dashboard'])
  await refreshAllStores()
  const canViewBeneficiaries = canReadVia(['Beneficiaries'])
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
    byCaseOwner: countBy(beneficiaries.map((b) => b.caseOwner).filter(Boolean)),
    followUps: canViewBeneficiaries
      ? beneficiaries.filter((b) => followUpStatuses.includes(b.status)).slice(0, followUpLimit)
      : [],
    recentActivity: canViewBeneficiaries
      ? [
          ...listAllRecentActivities()
            .filter((a) => {
              const b = beneficiaryStore.get(a.beneficiaryId)
              return b !== null && schoolIsReadable(b.school)
            })
            .map(({ id, beneficiaryId, beneficiaryName, action, actor, when }) => ({
              id,
              beneficiaryId,
              beneficiaryName,
              action,
              actor,
              when,
            })),
          ...recentActivity.filter((a) => {
            const b = beneficiaryStore.get(a.beneficiaryId)
            return b !== null && !b.archivedAt && schoolIsReadable(b.school)
          }),
        ].slice(0, 8)
      : [],
  }
}

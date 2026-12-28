import { Link, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { AlertCircle, Clock, UserCheck, Users } from 'lucide-react'
import { StatTile } from '@/components/dashboard/StatTile'
import { BarList } from '@/components/dashboard/BarList'
import { BeneficiaryIdentity } from '@/components/beneficiary/BeneficiaryIdentity'
import { BeneficiaryStatusBadge } from '@/components/beneficiary/BeneficiaryStatusBadge'
import { InfoPanel } from '@/components/ui/InfoPanel'
import { beneficiaryListParams, lastContactText } from '@/lib/beneficiaryList'
import type { BeneficiaryStatus } from '@/lib/beneficiaryStatus'
import { fetchDashboardSummary, noOwnerLabel } from '@/lib/dashboard'
import { useSignedInUser } from '@/lib/session'

const cardClass = 'min-w-0 rounded-xl border border-line bg-surface p-4'

const beneficiariesWithStatus = (status: BeneficiaryStatus) =>
  `/beneficiaries?${beneficiaryListParams({ search: '', stage: 'all', status, school: 'all', archived: false })}`

export function Dashboard() {
  const user = useSignedInUser()
  const navigate = useNavigate()
  const { data, isPending, isError } = useQuery({
    queryKey: ['dashboard-summary', user.memberId, user.role, user.scope],
    queryFn: fetchDashboardSummary,
  })

  if (isPending) return <p className="text-sm text-ink-soft">Loading dashboard…</p>
  if (isError) return <p className="text-sm text-danger">The dashboard could not be loaded. Try again shortly.</p>
  if (data === null) {
    return (
      <div className="animate-content-in space-y-6">
        <h1 className="text-2xl font-bold text-ink">Dashboard</h1>
        <InfoPanel title="No caseload figures for your role">
          <p>Your role ({user.role}) does not include beneficiary records, so their counts are not shown. Your own pages are in the menu.</p>
        </InfoPanel>
      </div>
    )
  }

  return (
    <div className="animate-content-in space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Dashboard</h1>
        <p className="text-sm text-ink-soft">Caseload at a glance and what needs attention.</p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatTile label="Beneficiaries" value={data.total} hint="All registered" icon={Users} />
        <StatTile label="Active" value={data.active} hint="Currently supported" icon={UserCheck} />
        <StatTile label="Needs follow-up" value={data.needsFollowUp} hint="Flagged by case owners" icon={AlertCircle} />
        <StatTile label="Awaiting placement" value={data.awaitingPlacement} hint="Not yet in a school" icon={Clock} />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <section className={`${cardClass} lg:col-span-2`}>
          <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
            <h2 className="text-sm font-semibold text-ink">Needs attention</h2>
            <div className="flex flex-wrap gap-x-3">
              {data.followUps.byStatus.map(({ status, count }) => (
                <Link key={status} to={beneficiariesWithStatus(status)} className="text-xs font-semibold text-action hover:text-action-hover">
                  {status} ({count})
                </Link>
              ))}
            </div>
          </div>
          {data.followUps.total > 0 && (
            <p className="mt-1 text-xs text-ink-soft">
              Showing {data.followUps.rows.length} of {data.followUps.total}, longest without contact first.
            </p>
          )}
          {data.followUps.total === 0 ? (
            <p className="mt-3 text-xs text-ink-soft">Nobody needs follow-up right now.</p>
          ) : (
            <ul className="mt-3 divide-y divide-line">
              {data.followUps.rows.map((b) => (
                <li key={b.id}>
                  <button
                    type="button"
                    onClick={() => navigate(`/beneficiaries/${encodeURIComponent(b.id)}`)}
                    className="flex w-full items-center justify-between gap-3 py-3 text-left hover:bg-surface-muted"
                  >
                    <BeneficiaryIdentity initials={b.initials} name={b.name} detail={`${b.school} · ${b.caseOwner || noOwnerLabel}`} />
                    <div className="flex shrink-0 flex-col items-end gap-1">
                      <BeneficiaryStatusBadge status={b.status} />
                      <span className="text-xs text-ink-soft">{lastContactText(b)}</span>
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>

        <BarList title="By status" items={data.byStatus} total={data.total} />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <section className={`${cardClass} lg:col-span-2`}>
          <h2 className="text-sm font-semibold text-ink">Recent activity</h2>
          {data.recentActivity.length === 0 ? (
            <p className="mt-3 text-xs text-ink-soft">No recent beneficiary activity recorded.</p>
          ) : (
          <ul className="mt-3 divide-y divide-line">
            {data.recentActivity.map((a) => (
              <li key={a.id} className="flex items-start justify-between gap-3 py-2.5 text-xs">
                <div className="min-w-0">
                  <p className="text-ink">{a.action}</p>
                  <p className="text-xs text-ink-soft">
                    <Link to={`/beneficiaries/${encodeURIComponent(a.beneficiaryId)}`} className="font-semibold text-action hover:text-action-hover">
                      {a.beneficiaryName}
                    </Link>{' '}
                    · by {a.actor}
                  </p>
                </div>
                <span className="shrink-0 text-xs text-ink-soft">{a.when}</span>
              </li>
            ))}
          </ul>
          )}
        </section>

        <BarList title="Caseload by owner" items={data.byCaseOwner} total={data.total} />
      </div>
    </div>
  )
}

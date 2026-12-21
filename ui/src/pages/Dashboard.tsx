import { Link, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { AlertCircle, Clock, UserCheck, Users } from 'lucide-react'
import { StatTile } from '@/components/dashboard/StatTile'
import { BarList } from '@/components/dashboard/BarList'
import { BeneficiaryIdentity } from '@/components/beneficiary/BeneficiaryIdentity'
import { BeneficiaryStatusBadge } from '@/components/beneficiary/BeneficiaryStatusBadge'
import { fetchDashboardSummary } from '@/lib/dashboard'

const cardClass = 'rounded-xl border border-line bg-surface p-5'

export function Dashboard() {
  const navigate = useNavigate()
  const { data, isPending, isError } = useQuery({
    queryKey: ['dashboard-summary'],
    queryFn: fetchDashboardSummary,
  })

  if (isPending) return <p className="text-sm text-ink-soft">Loading dashboard…</p>
  if (isError) return <p className="text-sm text-danger">The dashboard could not be loaded. Try again shortly.</p>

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
          <div className="flex items-center justify-between gap-3">
            <h2 className="text-base font-semibold text-ink">Needs attention</h2>
            <Link to="/beneficiaries" className="text-sm font-semibold text-action hover:text-action-hover">
              View all
            </Link>
          </div>
          {data.followUps.length === 0 ? (
            <p className="mt-4 text-sm text-ink-soft">Nobody needs follow-up right now.</p>
          ) : (
            <ul className="mt-3 divide-y divide-line">
              {data.followUps.map((b) => (
                <li key={b.id}>
                  <button
                    type="button"
                    onClick={() => navigate(`/beneficiaries/${b.id}`)}
                    className="flex w-full items-center justify-between gap-3 py-3 text-left hover:bg-surface-muted"
                  >
                    <BeneficiaryIdentity initials={b.initials} name={b.name} detail={`${b.school} · ${b.caseOwner}`} />
                    <div className="flex shrink-0 flex-col items-end gap-1">
                      <BeneficiaryStatusBadge status={b.status} />
                      <span className="text-xs text-ink-soft">Last contact {b.lastContact}</span>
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
          <h2 className="text-base font-semibold text-ink">Recent activity</h2>
          <ul className="mt-3 divide-y divide-line">
            {data.recentActivity.map((a) => (
              <li key={a.id} className="flex items-start justify-between gap-3 py-3 text-sm">
                <div className="min-w-0">
                  <p className="text-ink">{a.action}</p>
                  <p className="text-xs text-ink-soft">
                    <Link to={`/beneficiaries/${a.beneficiaryId}`} className="font-semibold text-action hover:text-action-hover">
                      {a.beneficiaryName}
                    </Link>{' '}
                    · by {a.actor}
                  </p>
                </div>
                <span className="shrink-0 text-xs text-ink-soft">{a.when}</span>
              </li>
            ))}
          </ul>
        </section>

        <BarList title="Caseload by owner" items={data.byCaseOwner} total={data.total} />
      </div>
    </div>
  )
}

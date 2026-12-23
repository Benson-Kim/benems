import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Info } from 'lucide-react'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate, formatDateTime } from '@/lib/dates'
import { reportingRules } from '@/lib/metricDefinitions'
import { fetchReportLabels, type ReportLabel } from '@/lib/reportLabels'
import { sectionFor } from '@/lib/nav'
import { toSafeInternalPath } from '@/lib/routeState'
import { canAccessPage } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'

function LabelRow({ label, canOpen }: { label: ReportLabel; canOpen: boolean }) {
  const complete = label.problems.length === 0
  return (
    <tr className="border-b border-line align-top">
      <td className="py-2.5 pr-3">
        {canOpen ? (
          <Link to={label.href} className="font-medium text-action hover:underline">
            {label.report}
          </Link>
        ) : (
          <span className="font-medium text-ink">{label.report}</span>
        )}
      </td>
      <td className="py-2.5 pr-3 text-ink-soft">{label.scope}</td>
      <td className="py-2.5 pr-3 text-ink tabular-nums">{formatDate(label.asOf)}</td>
      <td className="py-2.5 pr-3 text-ink tabular-nums">{formatDateTime(label.generatedAt)}</td>
      <td className="py-2.5 pr-3 text-ink">
        <ul className="space-y-0.5">
          {label.definitions.map((d) => (
            <li key={d}>{d}</li>
          ))}
        </ul>
      </td>
      <td className="py-2.5">
        <StatusPill
          label={complete ? 'Complete' : 'Needs attention'}
          tone={complete ? 'bg-success/10 text-success' : 'bg-warning/10 text-warning'}
        />
        {label.problems.map((p) => (
          <p key={p} className="mt-1 text-xs text-warning">
            {p}
          </p>
        ))}
      </td>
    </tr>
  )
}

export function ReportLabels() {
  const user = useSignedInUser()
  const { data, isPending, isError } = useQuery({ queryKey: ['report-labels'], queryFn: () => fetchReportLabels() })
  const complete = data?.rows.filter((r) => r.problems.length === 0).length
  const canOpenHref = (href: string) => {
    const safePath = toSafeInternalPath(href)
    if (!safePath) return false
    const sec = sectionFor(safePath)
    return !sec || canAccessPage(user, sec.label, safePath)
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Report labels</h1>
        <p className="text-sm text-ink-soft">What each report states about itself, so a figure is never read without its basis.</p>
      </div>

      <div className="flex items-start gap-2.5 rounded-xl bg-action/5 p-4 text-xs leading-relaxed text-ink-soft">
        <Info className="mt-0.5 size-4 shrink-0 text-action" aria-hidden="true" />
        <p>
          {reportingRules[0]} Versions come from{' '}
          <Link to="/metric-definitions" className="font-medium text-action hover:underline">
            Metric definitions
          </Link>
          , so a report that prints an old version is flagged here.
        </p>
      </div>

      <section className="rounded-xl border border-line bg-surface p-4">
        <h2 className="text-sm font-semibold text-ink">Reports</h2>
        {isError && <p className="mt-2 text-sm text-danger">The report labels could not be loaded. Try again shortly.</p>}
        {isPending && <p className="mt-2 text-sm text-ink-soft">Loading report labels…</p>}
        {data && (
          <>
            <p className="mt-1 text-xs text-ink-soft">
              {complete} of {data.total} reports carry complete labels.
            </p>
            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-line text-left text-xs font-medium text-ink-soft">
                    <th className="py-2 pr-3 font-medium">Report</th>
                    <th className="py-2 pr-3 font-medium">Scope</th>
                    <th className="py-2 pr-3 font-medium">As of</th>
                    <th className="py-2 pr-3 font-medium">Generated</th>
                    <th className="py-2 pr-3 font-medium">Definitions</th>
                    <th className="py-2 font-medium">Check</th>
                  </tr>
                </thead>
                <tbody>
                  {data.rows.map((r) => (
                    <LabelRow key={r.id} label={r} canOpen={canOpenHref(r.href)} />
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>
    </div>
  )
}

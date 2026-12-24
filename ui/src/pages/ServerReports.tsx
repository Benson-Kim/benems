import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Alert } from '@/components/access/AccessParts'
import { exportsApi, isSensitive, type ExportsApi } from '@/lib/exportsApi'
import { shown } from '@/lib/formErrors'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'

/** The reports the server can make for this person. Each file is asked for on the exports page. */
export function ServerReports({ api = exportsApi }: Readonly<{ api?: Pick<ExportsApi, 'datasets'> }>) {
  const user = useSignedInUser()
  const canExport = can(user, 'export.request', { grantExpiresAt: user.grantExpiresAt })
  const reports = useQuery({ queryKey: ['export-datasets'], queryFn: ({ signal }) => api.datasets(signal), enabled: canExport })

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Reports</h1>
        <p className="text-sm text-ink-soft">Standard reports on programme data, made by the server as PDF, CSV or JSON.</p>
      </div>
      {!canExport && <p className="text-sm text-ink-soft">Your role cannot export reports. Published figures are under Public projection.</p>}
      {canExport && reports.isPending && <p className="text-sm text-ink-soft">Loading reports…</p>}
      {canExport && reports.isError && <Alert>{shown(reports.error, 'The reports could not be loaded.')}</Alert>}
      {canExport && reports.data?.length === 0 && <p className="text-sm text-ink-soft">There is no report your role can export yet.</p>}
      {canExport && reports.data && reports.data.length > 0 && (
        <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
          {reports.data.map((r) => (
            <li key={r.key} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-sm">
              <div className="min-w-0">
                <p className="font-semibold text-ink">{r.label}</p>
                <p className="text-xs text-ink-soft">
                  {r.rowScope}. Columns:{' '}
                  {r.columns.map((c) => (isSensitive(c) ? `${c.label} (sensitive)` : c.label)).join(', ')}
                </p>
              </div>
              <Link to={`/exports?${new URLSearchParams({ report: r.key }).toString()}`} className="font-medium text-action hover:underline">
                Request export<span className="sr-only"> of {r.label}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

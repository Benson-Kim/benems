import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Info } from 'lucide-react'
import { StatusPill } from '@/components/ui/StatusPill'
import { downloadCsv } from '@/lib/csv'
import { formatDateTime } from '@/lib/dates'
import { UserFacingError } from '@/lib/errors'
import { inputClass, labelClass } from '@/lib/formStyles'
import {
  downloadExport,
  exportKinds,
  exportStateStyles,
  fetchExportAccess,
  fetchExports,
  minPurposeLength,
  reauthWindowMinutes,
  requestExport,
  signInAgain,
  snapshotLifetimeHours,
  type ExportTicket,
} from '@/lib/exports'

const buttonClass =
  'rounded-lg bg-action px-4 py-2 text-sm font-medium text-white hover:bg-action/90 disabled:cursor-not-allowed disabled:opacity-50'
const secondaryButtonClass =
  'rounded-lg border border-line px-3 py-1.5 text-sm font-medium text-ink hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-50'

const shown = (err: Error, fallback: string) => (err instanceof UserFacingError ? err.message : fallback)

function RequestForm() {
  const queryClient = useQueryClient()
  const [kindId, setKindId] = useState(exportKinds[0]?.id ?? '')
  const [purpose, setPurpose] = useState('')
  const kind = exportKinds.find((k) => k.id === kindId)
  const access = useQuery({
    queryKey: ['export-access'],
    queryFn: () => fetchExportAccess(),
    refetchInterval: (query) => (query.state.data?.reauthValidUntil ? 15_000 : false),
  })
  const refreshAccess = () => queryClient.invalidateQueries({ queryKey: ['export-access'] })
  const reauth = useMutation({ mutationFn: () => signInAgain(), onSettled: refreshAccess })
  const request = useMutation({
    mutationFn: () => requestExport({ kindId, purpose }),
    onSuccess: () => setPurpose(''),
    onSettled: () => Promise.all([refreshAccess(), queryClient.invalidateQueries({ queryKey: ['exports'] })]),
  })
  const reauthValid = access.data?.reauthValidUntil != null
  const purposeReady = purpose.trim().length >= minPurposeLength

  return (
    <section className="rounded-xl border border-line bg-surface p-5">
      <h2 className="text-base font-semibold text-ink">Request an export</h2>
      {access.isError && <p className="mt-2 text-sm text-danger">Your export access could not be checked. Try again shortly.</p>}
      {access.data && (
        <p className="mt-1 text-sm text-ink-soft">
          {access.data.user}, {access.data.role}.{' '}
          {access.data.canExport ? 'Export permission granted.' : 'This account has no export permission.'}
        </p>
      )}

      <form
        className="mt-4 space-y-4"
        onSubmit={(e) => {
          e.preventDefault()
          request.mutate()
        }}
      >
        <div className="space-y-1.5">
          <label htmlFor="export-kind" className={labelClass}>
            Report
          </label>
          <select id="export-kind" className={inputClass} value={kindId} onChange={(e) => setKindId(e.target.value)}>
            {exportKinds.map((k) => (
              <option key={k.id} value={k.id}>
                {k.label}
              </option>
            ))}
          </select>
        </div>

        {kind && (
          <dl className="grid gap-4 text-sm sm:grid-cols-3">
            <div>
              <dt className="text-xs font-medium text-ink-soft">Rows</dt>
              <dd className="text-ink">{kind.rowScope}</dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-ink-soft">Columns included</dt>
              <dd className="text-ink">{kind.columns.join(', ')}</dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-ink-soft">Never exported</dt>
              <dd className="text-ink">{kind.withheld.join(', ')}</dd>
            </div>
          </dl>
        )}

        <div className="space-y-1.5">
          <label htmlFor="export-purpose" className={labelClass}>
            Purpose
          </label>
          <textarea
            id="export-purpose"
            rows={2}
            className={inputClass}
            value={purpose}
            onChange={(e) => setPurpose(e.target.value)}
            placeholder="Why this export is needed and who will use it"
          />
          <p className="text-xs text-ink-soft">At least {minPurposeLength} characters. The purpose is kept with the snapshot.</p>
        </div>

        <div className="flex flex-wrap items-center gap-3 rounded-lg bg-surface-muted px-4 py-3 text-sm">
          {access.data &&
            (reauthValid ? (
              <p className="text-ink">Signed in again. Valid until {formatDateTime(access.data.reauthValidUntil!)}.</p>
            ) : (
              <p className="text-ink-soft">
                Last sign-in {formatDateTime(access.data.lastSignIn)}. Exports need a sign-in within the last {reauthWindowMinutes}{' '}
                minutes.
              </p>
            ))}
          {!reauthValid && (
            <button type="button" className={secondaryButtonClass} onClick={() => reauth.mutate()} disabled={reauth.isPending}>
              Sign in again
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="submit"
            className={buttonClass}
            disabled={!access.data?.canExport || !purposeReady || !reauthValid || request.isPending}
          >
            Create snapshot
          </button>
          {request.isError && <p className="text-sm text-danger">{shown(request.error, 'The snapshot could not be created. Try again.')}</p>}
          {request.data && (
            <p className="text-sm text-success">
              Ticket {request.data.id} is ready until {formatDateTime(request.data.expiresAt)}.
            </p>
          )}
        </div>
      </form>
    </section>
  )
}

function TicketRow({ ticket }: { ticket: ExportTicket }) {
  const queryClient = useQueryClient()
  const download = useMutation({
    mutationFn: () => downloadExport(ticket.id),
    onSuccess: (file) => downloadCsv(file.fileName, file.csv),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ['exports'] }),
  })

  return (
    <tr className="border-b border-line align-top">
      <td className="py-2.5 pr-3 font-medium text-ink tabular-nums">{ticket.id}</td>
      <td className="py-2.5 pr-3 text-ink">{ticket.kind}</td>
      <td className="py-2.5 pr-3 text-ink-soft">{ticket.purpose}</td>
      <td className="py-2.5 pr-3 text-ink tabular-nums">{formatDateTime(ticket.snapshotAt)}</td>
      <td className="py-2.5 pr-3 text-ink tabular-nums">{formatDateTime(ticket.expiresAt)}</td>
      <td className="py-2.5 pr-3">
        <StatusPill label={ticket.state} tone={exportStateStyles[ticket.state]} />
      </td>
      <td className="py-2.5 pr-3 text-right text-ink tabular-nums">{ticket.downloads}</td>
      <td className="py-2.5">
        <button
          type="button"
          className={secondaryButtonClass}
          onClick={() => download.mutate()}
          disabled={ticket.state === 'Expired' || download.isPending}
        >
          Download
        </button>
        {download.isError && <p className="mt-1 text-xs text-danger">{shown(download.error, 'This export could not be downloaded. Try again.')}</p>}
      </td>
    </tr>
  )
}

export function Exports() {
  const { data, isPending, isError } = useQuery({ queryKey: ['exports'], queryFn: () => fetchExports() })

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Exports</h1>
        <p className="text-sm text-ink-soft">Restricted, dated snapshots of a report, downloaded with a ticket.</p>
      </div>

      <div className="flex items-start gap-2.5 rounded-lg bg-action/5 px-4 py-3.5 text-sm text-ink-soft">
        <Info className="mt-0.5 size-4 shrink-0 text-action" />
        <p>
          An export needs export permission, a stated purpose and a sign-in within the last {reauthWindowMinutes} minutes. It
          makes a snapshot that expires after {snapshotLifetimeHours} hours. Each download checks your access and the permitted
          columns again. Files are CSV with formula markers neutralised, and exports are never emailed.
        </p>
      </div>

      <RequestForm />

      <section className="rounded-xl border border-line bg-surface p-5">
        <h2 className="text-base font-semibold text-ink">Your export tickets</h2>
        {isError && <p className="mt-2 text-sm text-danger">Your export tickets could not be loaded. Try again shortly.</p>}
        {isPending && <p className="mt-2 text-sm text-ink-soft">Loading tickets…</p>}
        {data && data.length === 0 && <p className="mt-2 text-sm text-ink-soft">No exports yet.</p>}
        {data && data.length > 0 && (
          <div className="mt-4 overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-line text-left text-xs font-medium text-ink-soft">
                  <th className="py-2 pr-3 font-medium">Ticket</th>
                  <th className="py-2 pr-3 font-medium">Report</th>
                  <th className="py-2 pr-3 font-medium">Purpose</th>
                  <th className="py-2 pr-3 font-medium">Snapshot</th>
                  <th className="py-2 pr-3 font-medium">Expires</th>
                  <th className="py-2 pr-3 font-medium">State</th>
                  <th className="py-2 pr-3 text-right font-medium">Downloads</th>
                  <th className="py-2 font-medium">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.map((t) => (
                  <TicketRow key={t.id} ticket={t} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}

import { useId, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Info } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { downloadAs, type DownloadFormat } from '@/lib/download'
import { DownloadMenu } from '@/components/ui/DownloadMenu'
import { isServerApiMode } from '@/lib/apiMode'
import { formatDateTime } from '@/lib/dates'
import { StepUpRequiredError, UserFacingError } from '@/lib/errors'
import { useSubmitLock } from '@/lib/useSubmitLock'
import { labelClass } from '@/lib/formStyles'
import { can, refusal } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import {
  downloadExport,
  exportKinds,
  exportStateStyles,
  fetchExportAccess,
  fetchExports,
  minPurposeLength,
  reauthWindowMinutes,
  requestExport,
  snapshotLifetimeHours,
  type ExportTicket,
} from '@/lib/exports'
import { TextArea } from '@/components/ui/TextArea'
import { useStepUpGate } from '@/components/auth/useStepUpGate'
import { Select } from '@/components/ui/Select'
import { ServerExports } from './ServerExports'

const shown = (err: Error, fallback: string) => (err instanceof UserFacingError ? err.message : fallback)

function RequestForm() {
  const queryClient = useQueryClient()
  const user = useSignedInUser()
  const permitted = can(user, 'export.request')
  const deniedReason = refusal(user, 'export.request')

  const fieldId = useId()
  const [kindId, setKindId] = useState(exportKinds[0]?.id ?? '')
  const [purpose, setPurpose] = useState('')
  const kind = exportKinds.find((k) => k.id === kindId)
  const access = useQuery({
    queryKey: ['export-access', user.memberId, user.role],
    queryFn: () => fetchExportAccess(),
    enabled: permitted,
    refetchInterval: (query) => (query.state.data?.reauthValidUntil ? 15_000 : false),
  })
  const refreshAccess = () => queryClient.invalidateQueries({ queryKey: ['export-access'] })
  const stepUp = useStepUpGate('create an export snapshot', () => void refreshAccess())
  const request = useMutation({
    mutationFn: () => requestExport({ kindId, purpose: purpose.trim() }),
    onSuccess: () => setPurpose(''),
    onSettled: () => Promise.all([refreshAccess(), queryClient.invalidateQueries({ queryKey: ['exports'] })]),
  })
  const { run, busy } = useSubmitLock()
  const reauthValid = access.data?.reauthValidUntil != null
  const purposeReady = purpose.trim().length >= minPurposeLength
  const canCreate = permitted && access.data?.canExport && purposeReady && reauthValid && !busy

  return (
    <section className="rounded-xl border border-line bg-surface p-4">
      <h2 className="text-sm font-semibold text-ink">Request an export</h2>
      {access.isError && <p className="mt-2 text-sm text-danger">Your export access could not be checked. Try again shortly.</p>}
      {deniedReason && (
        <p role="alert" className="mt-2 rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
          {deniedReason}
        </p>
      )}
      {access.data && (
        <p className="mt-1 text-xs text-ink-soft">
          {user.name}, {user.role}.{' '}
          {permitted && access.data.canExport ? 'Export permission granted.' : 'This account has no export permission.'}
        </p>
      )}

      <form
        className="mt-4 space-y-4"
        onSubmit={(e) => {
          e.preventDefault()
          if (!canCreate) return
          stepUp.requireStepUp(() => run(async () => void (await request.mutateAsync())).catch(onlyStepUp))
        }}
      >
        <div className="space-y-1.5">
          <label htmlFor={`${fieldId}-kind`} className={labelClass}>
            Report
          </label>
          <Select id={`${fieldId}-kind`} value={kindId} onChange={(v) => setKindId(v)}>
            {exportKinds.map((k) => (
              <option key={k.id} value={k.id}>
                {k.label}
              </option>
            ))}
          </Select>
        </div>

        {kind && (
          <dl className="grid gap-4 text-xs sm:grid-cols-3">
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
          <label htmlFor={`${fieldId}-purpose`} className={labelClass}>
            Purpose
          </label>
          <TextArea
            id={`${fieldId}-purpose`}
            rows={2}
            value={purpose}
            onChange={(e) => setPurpose(e.target.value)}
            placeholder="Why this export is needed and who will use it"
          />
          <p className="text-xs text-ink-soft">At least {minPurposeLength} characters. The purpose is kept with the snapshot.</p>
        </div>

        <div className="flex flex-wrap items-center gap-3 rounded-lg bg-surface-muted px-4 py-3 text-xs">
          {access.data &&
            (reauthValid ? (
              <p className="text-ink">Identity confirmed. Valid until {formatDateTime(access.data.reauthValidUntil!)}.</p>
            ) : (
              <p className="text-ink-soft">Exports need an MFA check within the last {reauthWindowMinutes} minutes.</p>
            ))}
          {permitted && access.data?.canExport && !reauthValid && (
            <Button type="button" size="sm" onClick={() => stepUp.requireStepUp(() => void refreshAccess())}>
              Confirm with MFA
            </Button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" variant="primary" disabled={!canCreate}>
            Create snapshot
          </Button>
          {request.isError && !(request.error instanceof StepUpRequiredError) && (
            <p role="alert" className="text-sm text-danger">
              {shown(request.error, 'The snapshot could not be created. Try again.')}
            </p>
          )}
          {request.isSuccess && request.data && (
            <p role="status" className="text-sm text-success">
              Ticket {request.data.id} is ready until {formatDateTime(request.data.expiresAt)}.
            </p>
          )}
        </div>
      </form>
      {stepUp.modal}
    </section>
  )
}

function TicketRow({ ticket, canDownload }: { ticket: ExportTicket; canDownload: boolean }) {
  const queryClient = useQueryClient()
  const stepUp = useStepUpGate('download this export')
  const download = useMutation({
    mutationFn: async (format: DownloadFormat) => downloadAs(await downloadExport(ticket.id), format),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ['exports'] }),
  })
  const { run, busy } = useSubmitLock()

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
        <DownloadMenu
          size="sm"
          onPick={(format) => stepUp.requireStepUp(() => run(() => download.mutateAsync(format)).catch(onlyStepUp))}
          disabled={!canDownload || ticket.state === 'Expired' || busy}
        />
        {download.isError && !(download.error instanceof StepUpRequiredError) && <p className="mt-1 text-xs text-danger">{shown(download.error, 'This export could not be downloaded. Try again.')}</p>}
        {stepUp.modal}
      </td>
    </tr>
  )
}

// The mutation shows its own error; only a step-up refusal goes back to the gate
const onlyStepUp = (err: unknown) => {
  if (err instanceof StepUpRequiredError) throw err
}

function DemoExports() {
  const user = useSignedInUser()
  const canDownload = can(user, 'export.request')
  const { data, isPending, isError } = useQuery({
    queryKey: ['exports', user.memberId, user.role],
    queryFn: () => fetchExports(),
  })

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Exports</h1>
        <p className="text-sm text-ink-soft">Restricted, dated snapshots of a report, downloaded with a ticket.</p>
      </div>

      <div className="flex items-start gap-2.5 rounded-xl bg-action/5 p-4 text-xs leading-relaxed text-ink-soft">
        <Info className="mt-0.5 size-4 shrink-0 text-action" aria-hidden="true" />
        <p>
          An export needs export permission, a stated purpose and an MFA check within the last {reauthWindowMinutes} minutes. It
          makes a snapshot that expires after {snapshotLifetimeHours} hours. Each download checks your access and the permitted
          columns again. Files come as PDF, CSV or JSON, CSV with formula markers neutralised, and exports are never emailed.
        </p>
      </div>

      <RequestForm key={`${user.memberId}:${user.role}`} />

      <section className="rounded-xl border border-line bg-surface p-4">
        <h2 className="text-sm font-semibold text-ink">Your export tickets</h2>
        {isError && <p className="mt-2 text-sm text-danger">Your export tickets could not be loaded. Try again shortly.</p>}
        {isPending && <p className="mt-2 text-sm text-ink-soft">Loading tickets…</p>}
        {data && data.length === 0 && <p className="mt-2 text-xs text-ink-soft">No exports yet.</p>}
        {data && data.length > 0 && (
          <div className="animate-content-in relative mt-4 overflow-x-auto">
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
                  <TicketRow key={t.id} ticket={t} canDownload={canDownload} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}

export function Exports() {
  return isServerApiMode ? <ServerExports /> : <DemoExports />
}

import { useId, useState } from 'react'
import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { Info } from 'lucide-react'
import { Alert } from '@/components/access/AccessParts'
import { useStepUpGate } from '@/components/auth/useStepUpGate'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { StatusPill } from '@/components/ui/StatusPill'
import { TextArea } from '@/components/ui/TextArea'
import { Checkbox } from '@/components/ui/Toggles'
import { formatDateTime } from '@/lib/dates'
import { downloadFormats, type DownloadFormat } from '@/lib/download'
import { createExportPolling, isUnfinished } from '@/lib/exportPolling'
import {
  exportsApi,
  isOwnRequest,
  isSensitive,
  MAX_TEXT,
  MIN_PURPOSE,
  noteProblem,
  OWN_REQUEST,
  purposeProblem,
  type ExportDataset,
  type ExportsApi,
  type ExportStatus,
  type ServerExport,
} from '@/lib/exportsApi'
import { reportUnlessStepUp, shown } from '@/lib/formErrors'
import { labelClass } from '@/lib/formStyles'
import { useKeyedIdempotency } from '@/lib/idempotency'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { useSubmitLock } from '@/lib/useSubmitLock'

const STATUS: Record<ExportStatus, { label: string; tone: string }> = {
  awaiting_approval: { label: 'Waiting for approval', tone: 'bg-warning/10 text-warning' },
  queued: { label: 'Being prepared', tone: 'bg-action/10 text-action' },
  processing: { label: 'Being prepared', tone: 'bg-action/10 text-action' },
  ready: { label: 'Ready', tone: 'bg-success/10 text-success' },
  declined: { label: 'Declined', tone: 'bg-danger/10 text-danger' },
  failed: { label: 'Failed', tone: 'bg-danger/10 text-danger' },
  expired: { label: 'Expired', tone: '' },
}

const formatNames = Object.keys(downloadFormats) as DownloadFormat[]
const rowText = (count: number) => `${count} ${count === 1 ? 'row' : 'rows'}`

function RequestForm({ api }: Readonly<{ api: ExportsApi }>) {
  const queryClient = useQueryClient()
  const [params] = useSearchParams()
  const ids = { report: useId(), format: useId(), purpose: useId() }
  const datasets = useQuery({ queryKey: ['export-datasets'], queryFn: ({ signal }) => api.datasets(signal) })
  const [picked, setPicked] = useState<string | null>(null)
  const [format, setFormat] = useState<DownloadFormat>('csv')
  const [purpose, setPurpose] = useState('')
  const [sensitive, setSensitive] = useState<readonly string[]>([])
  const [error, setError] = useState<string | null>(null)
  const [requested, setRequested] = useState<ServerExport | null>(null)
  const keys = useKeyedIdempotency()
  const { run, busy } = useSubmitLock()
  const stepUp = useStepUpGate('request this export')

  const key = picked ?? params.get('report')
  const dataset: ExportDataset | undefined = datasets.data?.find((d) => d.key === key) ?? datasets.data?.[0]
  const optional = dataset?.columns.filter(isSensitive) ?? []

  const submit = () => {
    if (!dataset) return
    setRequested(null)
    const problem = purposeProblem(purpose)
    if (problem) return setError(problem)
    const intent = JSON.stringify([dataset.key, format, purpose.trim(), [...sensitive].sort()])
    stepUp.requireStepUp(() =>
      run(async () => {
        setError(null)
        const created = await api.create({ dataset, format, purpose, sensitiveColumns: sensitive }, keys.keyFor(intent))
        keys.done(intent)
        setPurpose('')
        setSensitive([])
        setRequested(created)
        void queryClient.invalidateQueries({ queryKey: ['server-exports'] })
      }).catch(reportUnlessStepUp(setError, 'The export could not be requested.')),
    )
  }

  return (
    <section className="rounded-xl border border-line bg-surface p-4">
      <h2 className="text-sm font-semibold text-ink">Request an export</h2>
      {datasets.isPending && <p className="mt-2 text-sm text-ink-soft">Loading reports…</p>}
      {datasets.isError && (
        <div className="mt-2">
          <Alert>{shown(datasets.error, 'The reports could not be loaded.')}</Alert>
        </div>
      )}
      {datasets.data?.length === 0 && <p className="mt-2 text-sm text-ink-soft">There is no report your role can export yet.</p>}
      {dataset && (
        <form
          className="mt-4 space-y-4"
          aria-busy={busy}
          onSubmit={(e) => {
            e.preventDefault()
            submit()
          }}
        >
          <div className="grid gap-4 sm:grid-cols-[1fr_12rem]">
            <div className="space-y-1.5">
              <label htmlFor={ids.report} className={labelClass}>
                Report
              </label>
              <Select
                id={ids.report}
                value={dataset.key}
                disabled={busy}
                onChange={(next) => {
                  setPicked(next)
                  setSensitive([])
                }}
              >
                {datasets.data?.map((d) => (
                  <option key={d.key} value={d.key}>
                    {d.label}
                  </option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <label htmlFor={ids.format} className={labelClass}>
                File type
              </label>
              <Select id={ids.format} value={format} disabled={busy} onChange={(next) => setFormat(next as DownloadFormat)}>
                {formatNames.map((f) => (
                  <option key={f} value={f}>
                    {f.toUpperCase()}
                  </option>
                ))}
              </Select>
            </div>
          </div>

          <dl className="grid gap-4 text-xs sm:grid-cols-3">
            <div>
              <dt className="font-medium text-ink-soft">Rows</dt>
              <dd className="text-ink">{dataset.rowScope}</dd>
            </div>
            <div>
              <dt className="font-medium text-ink-soft">Columns included</dt>
              <dd className="text-ink">
                {dataset.columns
                  .filter((c) => !isSensitive(c))
                  .map((c) => c.label)
                  .join(', ') || 'None'}
              </dd>
            </div>
            <div>
              <dt className="font-medium text-ink-soft">Never exported</dt>
              <dd className="text-ink">{dataset.withheld.join(', ') || 'Nothing is held back'}</dd>
            </div>
          </dl>

          {optional.length > 0 && (
            <fieldset className="space-y-2">
              <legend className={labelClass}>Sensitive columns</legend>
              <p className="text-xs text-ink-soft">Left out unless you choose them. An export with one always waits for a second person.</p>
              <div className="flex flex-wrap gap-x-6 gap-y-2">
                {optional.map((c) => (
                  <Checkbox
                    key={c.key}
                    label={c.label}
                    checked={sensitive.includes(c.key)}
                    disabled={busy}
                    onChange={(e) => setSensitive(e.target.checked ? [...sensitive, c.key] : sensitive.filter((k) => k !== c.key))}
                  />
                ))}
              </div>
            </fieldset>
          )}

          <div className="space-y-1.5">
            <label htmlFor={ids.purpose} className={labelClass}>
              Purpose
            </label>
            <TextArea
              id={ids.purpose}
              rows={2}
              maxLength={MAX_TEXT}
              value={purpose}
              disabled={busy}
              onChange={(e) => setPurpose(e.target.value)}
              placeholder="Why this export is needed and who will use it"
            />
            <p className="text-xs text-ink-soft">At least {MIN_PURPOSE} characters. The purpose is kept with the export.</p>
          </div>

          {error && <Alert>{error}</Alert>}
          {requested && (
            <Alert tone="success">
              {requested.status === 'awaiting_approval'
                ? `Your export of ${rowText(requested.rowCount)} is waiting for a second person to approve it.`
                : `Your export of ${rowText(requested.rowCount)} is being prepared. It appears below when it is ready.`}
            </Alert>
          )}
          <Button type="submit" variant="primary" disabled={busy}>
            {busy ? 'Requesting…' : 'Request export'}
          </Button>
        </form>
      )}
      {stepUp.modal}
    </section>
  )
}

const describe = (item: ServerExport) => `${item.datasetLabel} · ${item.format.toUpperCase()} · ${rowText(item.rowCount)}`

function OwnExport({ item, api }: Readonly<{ item: ServerExport; api: ExportsApi }>) {
  const queryClient = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const { run, busy } = useSubmitLock()
  const stepUp = useStepUpGate('download this export')
  const { label, tone } = STATUS[item.status]

  const download = () =>
    stepUp.requireStepUp(() =>
      run(async () => {
        setError(null)
        try {
          await api.download(item)
        } finally {
          void queryClient.invalidateQueries({ queryKey: ['server-exports'] })
        }
      }).catch(reportUnlessStepUp(setError, 'This export could not be downloaded.')),
    )

  return (
    <li className="space-y-2 px-4 py-3 text-sm" aria-busy={busy}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="font-medium text-ink">{describe(item)}</p>
          <p className="break-words text-xs text-ink-soft">{item.purpose}</p>
          <p className="text-xs text-ink-soft">
            Requested {formatDateTime(item.createdAt)}
            {item.status === 'ready' && `, available until ${formatDateTime(item.expiresAt)}`}
          </p>
          {item.decisionNote && <p className="break-words text-xs text-ink-soft">Reason given: {item.decisionNote}</p>}
        </div>
        <div className="flex items-center gap-3">
          <StatusPill label={label} tone={tone} />
          {item.status === 'ready' && (
            <Button size="sm" disabled={busy} onClick={download}>
              {busy ? 'Downloading…' : 'Download'}
            </Button>
          )}
        </div>
      </div>
      {error && <Alert>{error}</Alert>}
      {stepUp.modal}
    </li>
  )
}

function OwnExports({ api }: Readonly<{ api: ExportsApi }>) {
  const [polling] = useState(createExportPolling)
  const list = useInfiniteQuery({
    queryKey: ['server-exports', 'own'],
    queryFn: ({ pageParam, signal }) => api.listOwn(pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.nextCursor,
    staleTime: 0,
    refetchInterval: ({ state }) =>
      polling.next({
        rows: state.data?.pages.flatMap((p) => p.rows) ?? [],
        updatedAt: state.dataUpdatedAt,
        failing: state.status === 'error' || state.fetchFailureCount > 0,
      }),
  })
  const rows = list.data?.pages.flatMap((p) => p.rows) ?? []
  const failing = list.isError || list.failureCount > 0
  const gaveUp = !failing && rows.some(isUnfinished) && polling.next({ rows, updatedAt: list.dataUpdatedAt, failing }) === false

  const refresh = () => {
    polling.restart()
    void list.refetch()
  }

  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-sm font-semibold text-ink">Your exports</h2>
        <Button size="sm" disabled={list.isFetching} onClick={refresh}>
          Refresh
        </Button>
      </div>
      {list.isPending && <p className="text-sm text-ink-soft">Loading…</p>}
      {list.isError && <Alert>{shown(list.error, 'Your exports could not be loaded.')}</Alert>}
      {gaveUp && <p className="text-xs text-ink-soft">This list has stopped updating by itself. Refresh it to look again.</p>}
      {list.data && rows.length === 0 && (
        <p className="text-sm text-ink-soft">{list.hasNextPage ? 'Nothing to show here yet. Show more to keep looking.' : 'No exports yet.'}</p>
      )}
      {rows.length > 0 && (
        <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
          {rows.map((item) => (
            <OwnExport key={item.id} item={item} api={api} />
          ))}
        </ul>
      )}
      {list.hasNextPage && (
        <Button size="sm" disabled={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
          Show more
        </Button>
      )}
    </section>
  )
}

function WaitingExport({ item, api }: Readonly<{ item: ServerExport; api: ExportsApi }>) {
  const queryClient = useQueryClient()
  const user = useSignedInUser()
  const noteId = useId()
  const [note, setNote] = useState('')
  const [error, setError] = useState<string | null>(null)
  const keys = useKeyedIdempotency()
  const { run, busy } = useSubmitLock()
  const stepUp = useStepUpGate('decide on this export')

  const decide = (decision: 'approve' | 'decline') => {
    const problem = noteProblem(note)
    if (problem) return setError(problem)
    const intent = JSON.stringify([decision, note.trim()])
    stepUp.requireStepUp(() =>
      run(async () => {
        setError(null)
        try {
          await api.decide(item, decision, note, keys.keyFor(intent))
          keys.done(intent)
        } finally {
          void queryClient.invalidateQueries({ queryKey: ['server-exports'] })
        }
      }).catch(reportUnlessStepUp(setError, 'Your decision could not be saved.')),
    )
  }

  return (
    <li className="space-y-3 px-4 py-3 text-sm" aria-busy={busy}>
      <div>
        <p className="font-medium text-ink">{describe(item)}</p>
        <p className="break-words text-xs text-ink-soft">{item.purpose}</p>
        <p className="text-xs text-ink-soft">Columns: {item.columns.join(', ')}</p>
        <p className="text-xs text-ink-soft">
          Requested {formatDateTime(item.createdAt)}, waits until {formatDateTime(item.expiresAt)}
        </p>
      </div>
      {isOwnRequest(item, user.accountId) ? (
        <p className="text-xs text-ink-soft">{OWN_REQUEST}</p>
      ) : (
        <>
          <div className="space-y-1.5">
            <label htmlFor={noteId} className={labelClass}>
              Your reason
            </label>
            <TextArea id={noteId} rows={1} maxLength={MAX_TEXT} value={note} disabled={busy} onChange={(e) => setNote(e.target.value)} />
            <p className="text-xs text-ink-soft">The person who asked can read this.</p>
          </div>
          {error && <Alert>{error}</Alert>}
          <div className="flex gap-2">
            <Button size="sm" variant="primary" disabled={busy} onClick={() => decide('approve')}>
              Approve
            </Button>
            <Button size="sm" disabled={busy} onClick={() => decide('decline')}>
              Decline
            </Button>
          </div>
        </>
      )}
      {stepUp.modal}
    </li>
  )
}

function WaitingExports({ api }: Readonly<{ api: ExportsApi }>) {
  const list = useInfiniteQuery({
    queryKey: ['server-exports', 'waiting'],
    queryFn: ({ pageParam, signal }) => api.listWaiting(pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.nextCursor,
    staleTime: 0,
  })
  const rows = list.data?.pages.flatMap((p) => p.rows) ?? []

  return (
    <section className="space-y-3">
      <h2 className="text-sm font-semibold text-ink">Waiting for your approval</h2>
      {list.isPending && <p className="text-sm text-ink-soft">Loading…</p>}
      {list.isError && <Alert>{shown(list.error, 'Exports waiting for approval could not be loaded.')}</Alert>}
      {/* A page can be empty and still have a next one: the server leaves out exports this person may not decide on */}
      {list.data && rows.length === 0 && (
        <p className="text-sm text-ink-soft">
          {list.hasNextPage ? 'None of the newest exports are for you to decide. Show more to keep looking.' : 'Nothing is waiting for you.'}
        </p>
      )}
      {rows.length > 0 && (
        <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
          {rows.map((item) => (
            <WaitingExport key={item.id} item={item} api={api} />
          ))}
        </ul>
      )}
      {list.hasNextPage && (
        <Button size="sm" disabled={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
          Show more
        </Button>
      )}
    </section>
  )
}

/** Exports made by the server, which decides who gets which rows and records every request and download. */
export function ServerExports({ api = exportsApi }: Readonly<{ api?: ExportsApi }>) {
  const user = useSignedInUser()
  const grant = { grantExpiresAt: user.grantExpiresAt }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Exports</h1>
        <p className="text-sm text-ink-soft">Ask for a report as a file, limited to the records you may see.</p>
      </div>
      <div className="flex items-start gap-2.5 rounded-xl bg-action/5 p-4 text-xs leading-relaxed text-ink-soft">
        <Info className="mt-0.5 size-4 shrink-0 text-action" aria-hidden="true" />
        <p>
          Every request and download is recorded, and both ask you to confirm it is you. A large export of personal data, or one with
          a sensitive column, waits until a second person approves it. Files are kept for a short time and are never emailed.
        </p>
      </div>
      <RequestForm key={`${user.memberId}:${user.role}`} api={api} />
      {can(user, 'export.approve', grant) && <WaitingExports api={api} />}
      <OwnExports api={api} />
    </div>
  )
}

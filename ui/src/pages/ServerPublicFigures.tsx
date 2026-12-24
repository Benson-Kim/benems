import { useId, useState } from 'react'
import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { Info } from 'lucide-react'
import { Alert } from '@/components/access/AccessParts'
import { useStepUpGate } from '@/components/auth/useStepUpGate'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDateTime } from '@/lib/dates'
import { reportUnlessStepUp, shown } from '@/lib/formErrors'
import { labelClass } from '@/lib/formStyles'
import { useKeyedIdempotency } from '@/lib/idempotency'
import { can } from '@/lib/permissions'
import { publicFiguresApi, type Publication, type PublicFigureSet, type PublicFiguresApi } from '@/lib/publicFiguresApi'
import { useSignedInUser } from '@/lib/session'
import { useSubmitLock } from '@/lib/useSubmitLock'

function Figures({ set }: Readonly<{ set: PublicFigureSet }>) {
  return (
    <div className="space-y-4">
      <p className="text-sm text-ink">
        Everyone counted: <span className="font-semibold tabular-nums">{set.total.text}</span>
      </p>
      <div className="grid gap-4 xl:grid-cols-2">
        {set.tables.map((table) => (
          <section key={table.key} className="rounded-xl border border-line bg-surface p-4">
            <h4 className="text-sm font-semibold text-ink">{table.title}</h4>
            {table.definition && <p className="mt-1 text-xs text-ink-soft">{table.definition}</p>}
            {table.cells.length === 0 ? (
              <p className="mt-4 text-sm text-ink-soft">Every group is suppressed.</p>
            ) : (
              <table className="mt-4 w-full text-sm">
                <thead>
                  <tr className="border-b border-line text-left text-xs text-ink-soft">
                    <th className="py-2 pr-3 font-medium">Group</th>
                    <th className="py-2 text-right font-medium">Count</th>
                  </tr>
                </thead>
                <tbody>
                  {table.cells.map((cell) => (
                    <tr key={cell.label} className="border-b border-line last:border-0">
                      <td className="py-2 pr-3 text-ink">{cell.label}</td>
                      <td className="py-2 text-right tabular-nums text-ink">{cell.text}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        ))}
      </div>
    </div>
  )
}

function Published({ api }: Readonly<{ api: PublicFiguresApi }>) {
  const published = useQuery({ queryKey: ['public-figures', 'published'], queryFn: () => api.published() })
  return (
    <section className="space-y-4">
      {published.data && (
        <div className="flex items-start gap-2.5 rounded-xl bg-action/5 p-4 text-xs leading-relaxed text-ink-soft">
          <Info className="mt-0.5 size-4 shrink-0 text-action" aria-hidden="true" />
          <p>
            A group smaller than {published.data.smallestGroup} is suppressed, and so is any other figure that would let it be worked
            out, also by comparing with earlier figures. Every suppressed figure reads the same.
          </p>
        </div>
      )}
      <h2 className="text-lg font-semibold text-ink">Published</h2>
      {published.isPending && <p className="text-sm text-ink-soft">Loading figures…</p>}
      {published.isError && <Alert>{shown(published.error, 'The public figures could not be loaded.')}</Alert>}
      {published.data?.sets.length === 0 && <p className="text-sm text-ink-soft">No figures have been published yet.</p>}
      {published.data?.sets.map((set) => (
        <article key={set.source} className="space-y-3">
          <div>
            <h3 className="font-semibold text-ink">{set.title}</h3>
            <p className="text-xs text-ink-soft">
              {set.coverage}. As of {formatDateTime(set.asOf)}, definition version {set.definitionVersion}.
            </p>
          </div>
          <Figures set={set} />
        </article>
      ))}
    </section>
  )
}

function Prepare({ api }: Readonly<{ api: PublicFiguresApi }>) {
  const queryClient = useQueryClient()
  const id = useId()
  const sources = useQuery({ queryKey: ['public-figures', 'sources'], queryFn: () => api.sources() })
  const [picked, setPicked] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const { run, busy } = useSubmitLock()
  const stepUp = useStepUpGate('prepare public figures')
  const source = sources.data?.find((s) => s.key === picked) ?? sources.data?.[0]

  const prepare = () => {
    if (!source) return
    stepUp.requireStepUp(
      () =>
        run(async () => {
          setError(null)
          await api.prepare(source.key)
          void queryClient.invalidateQueries({ queryKey: ['public-figures'] })
        }).catch(reportUnlessStepUp(setError, 'The figures could not be prepared.')),
      { askFirst: false },
    )
  }

  return (
    <div className="space-y-3" aria-busy={busy}>
      {sources.isError && <Alert>{shown(sources.error, 'The list of figures could not be loaded.')}</Alert>}
      {sources.data?.length === 0 && <p className="text-sm text-ink-soft">There are no figures to prepare yet.</p>}
      {source && (
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-60 space-y-1.5">
            <label htmlFor={id} className={labelClass}>
              Figures
            </label>
            <Select id={id} value={source.key} disabled={busy} onChange={setPicked}>
              {sources.data?.map((s) => (
                <option key={s.key} value={s.key}>
                  {s.title}
                </option>
              ))}
            </Select>
          </div>
          <Button variant="primary" disabled={busy} onClick={prepare}>
            {busy ? 'Preparing…' : 'Prepare a draft'}
          </Button>
        </div>
      )}
      {error && <Alert>{error}</Alert>}
      {stepUp.modal}
    </div>
  )
}

function Draft({ draft, api }: Readonly<{ draft: Publication; api: PublicFiguresApi }>) {
  const queryClient = useQueryClient()
  const user = useSignedInUser()
  const [error, setError] = useState<string | null>(null)
  const keys = useKeyedIdempotency()
  const { run, busy } = useSubmitLock()
  const stepUp = useStepUpGate('decide on these figures')
  const ownDraft = draft.preparedById === user.accountId
  const canPublish = can(user, 'publication.publish', { grantExpiresAt: user.grantExpiresAt })

  const settle = (step: 'publish' | 'discard', fallback: string) =>
    stepUp.requireStepUp(
      () =>
        run(async () => {
          setError(null)
          try {
            await api[step](draft.id, keys.keyFor(step))
            keys.done(step)
          } finally {
            void queryClient.invalidateQueries({ queryKey: ['public-figures'] })
          }
        }).catch(reportUnlessStepUp(setError, fallback)),
      { askFirst: step === 'publish' },
    )

  return (
    <article className="space-y-3 rounded-xl border border-line bg-surface-muted p-4" aria-busy={busy}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="font-semibold text-ink">{draft.figures.title}</h3>
          <p className="text-xs text-ink-soft">
            {draft.figures.coverage}. As of {formatDateTime(draft.figures.asOf)}
            {draft.expiresAt && `, publish before ${formatDateTime(draft.expiresAt)}`}.
          </p>
        </div>
        <StatusPill label="Draft" tone="bg-warning/10 text-warning" />
      </div>
      <Figures set={draft.figures} />
      {error && <Alert>{error}</Alert>}
      <div className="flex flex-wrap items-center gap-2">
        {canPublish && !ownDraft && (
          <Button size="sm" variant="primary" disabled={busy} onClick={() => settle('publish', 'The figures could not be published.')}>
            Publish
          </Button>
        )}
        <Button size="sm" disabled={busy} onClick={() => settle('discard', 'The draft could not be discarded.')}>
          Discard
        </Button>
        {ownDraft && <p className="text-xs text-ink-soft">Someone else has to publish the figures you prepared.</p>}
      </div>
      {stepUp.modal}
    </article>
  )
}

function Drafts({ api }: Readonly<{ api: PublicFiguresApi }>) {
  const list = useInfiniteQuery({
    queryKey: ['public-figures', 'drafts'],
    queryFn: ({ pageParam }) => api.list(pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.nextCursor,
  })
  const drafts = list.data?.pages.flatMap((p) => p.rows).filter((p) => p.status === 'draft') ?? []
  return (
    <div className="space-y-4">
      {list.isPending && <p className="text-sm text-ink-soft">Loading drafts…</p>}
      {list.isError && <Alert>{shown(list.error, 'Drafts could not be loaded.')}</Alert>}
      {list.data && drafts.length === 0 && !list.hasNextPage && <p className="text-sm text-ink-soft">No draft is waiting.</p>}
      {drafts.map((draft) => (
        <Draft key={draft.id} draft={draft} api={api} />
      ))}
      {list.hasNextPage && (
        <Button size="sm" disabled={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
          Show more
        </Button>
      )}
    </div>
  )
}

/** Figures the server has made safe to publish. One person prepares them and another publishes them. */
export function ServerPublicFigures({ api = publicFiguresApi }: Readonly<{ api?: PublicFiguresApi }>) {
  const user = useSignedInUser()
  const grant = { grantExpiresAt: user.grantExpiresAt }
  const canPrepare = can(user, 'publication.prepare', grant)

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Public projection</h1>
        <p className="text-sm text-ink-soft">The dated, approved counts that may be shown in public impact reporting.</p>
      </div>
      <Published api={api} />
      {(canPrepare || can(user, 'publication.publish', grant)) && (
        <section className="space-y-4">
          <h2 className="text-lg font-semibold text-ink">Drafts</h2>
          {canPrepare && <Prepare api={api} />}
          <Drafts api={api} />
        </section>
      )}
    </div>
  )
}

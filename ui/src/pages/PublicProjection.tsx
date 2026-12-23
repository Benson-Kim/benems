import { useQuery } from '@tanstack/react-query'
import { Info } from 'lucide-react'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate } from '@/lib/dates'
import { fetchPublicProjection, suppressionThreshold, type ProjectionTable } from '@/lib/publicProjection'

/** Every hidden count reads the same, so the page never says which hidden cell was the small one. */
function Count({ value }: { value: number | null }) {
  return value === null ? <span className="text-ink-soft">Hidden</span> : <>{value}</>
}

function TableCard({ table }: { table: ProjectionTable }) {
  return (
    <section className="rounded-xl border border-line bg-surface p-4">
      <h2 className="text-sm font-semibold text-ink">{table.title}</h2>
      <p className="mt-1 text-xs text-ink-soft">{table.definition}</p>
      <table className="mt-4 w-full text-sm">
        <thead>
          <tr className="border-b border-line text-left text-xs font-medium text-ink-soft">
            <th className="py-2 pr-3 font-medium">Group</th>
            <th className="py-2 pr-3 text-right font-medium">Graduates</th>
            <th className="py-2 font-medium">Suppression</th>
          </tr>
        </thead>
        <tbody>
          {table.cells.map((c) => (
            <tr key={c.label} className="border-b border-line">
              <td className="py-2 pr-3 text-ink">{c.label}</td>
              <td className="py-2 pr-3 text-right tabular-nums text-ink">
                <Count value={c.value} />
              </td>
              <td className="py-2 text-xs text-ink-soft">{c.suppressed ?? '—'}</td>
            </tr>
          ))}
          <tr>
            <td className="py-2 pr-3 font-medium text-ink">Total</td>
            <td className="py-2 pr-3 text-right font-medium tabular-nums text-ink">
              <Count value={table.total} />
            </td>
            <td className="py-2 text-xs text-ink-soft">{table.total === null ? 'Suppressed' : '—'}</td>
          </tr>
        </tbody>
      </table>
    </section>
  )
}

export function PublicProjection() {
  const { data, isPending, isError } = useQuery({ queryKey: ['public-projection'], queryFn: fetchPublicProjection })

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Public projection</h1>
        <p className="text-sm text-ink-soft">The dated, approved counts that may be shown in public impact reporting.</p>
      </div>

      <div className="flex items-start gap-2.5 rounded-xl bg-action/5 p-4 text-xs leading-relaxed text-ink-soft">
        <Info className="mt-0.5 size-4 shrink-0 text-action" aria-hidden="true" />
        <p>
          Cells below {suppressionThreshold} are suppressed, a second cell is suppressed when one hidden cell could be worked out
          from the total, and the total is hidden whenever it would let the hidden cells be reconstructed. The tables cover the same
          graduates, so once the total is hidden in one it is hidden in all, and each table hides enough cells that its shown counts
          never add up to it. This is a proposed safeguard, not proof of anonymization: identifying combinations are reviewed
          before approval. Public material uses approved, dated slides, never this live page.
        </p>
      </div>

      {isError && <p className="text-sm text-danger">The public projection could not be loaded. Try again shortly.</p>}
      {isPending && <p className="text-sm text-ink-soft">Loading the projection…</p>}

      {data && (
        <>
          <section className="rounded-xl border border-line bg-surface p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-sm font-semibold text-ink">Report details</h2>
              <StatusPill
                label={data.approval.state}
                tone={
                  /approved|published/i.test(data.approval.state)
                    ? 'bg-success/10 text-success'
                    : /rejected|revoked|blocked/i.test(data.approval.state)
                      ? 'bg-danger/10 text-danger'
                      : 'bg-warning/10 text-warning'
                }
              />
            </div>
            <dl className="mt-4 grid gap-4 text-xs sm:grid-cols-2 xl:grid-cols-4">
              <div>
                <dt className="text-xs font-medium text-ink-soft">Scope</dt>
                <dd className="text-ink">{data.scope}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium text-ink-soft">As of</dt>
                <dd className="text-ink tabular-nums">{formatDate(data.asOf)}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium text-ink-soft">Generated</dt>
                <dd className="text-ink tabular-nums">{formatDate(data.generatedAt)}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium text-ink-soft">Definition version</dt>
                <dd className="text-ink">{data.definitionVersion}</dd>
              </div>
            </dl>
            <p className="mt-4 text-xs text-ink-soft">
              Publication waits for gate {data.approval.gate} ({data.approval.owner}). Until then these counts stay internal.
            </p>
          </section>

          <div className="grid gap-6 xl:grid-cols-2">
            {data.tables.map((t) => (
              <TableCard key={t.title} table={t} />
            ))}
          </div>
        </>
      )}
    </div>
  )
}

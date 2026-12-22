import { useId } from 'react'
import { useQuery } from '@tanstack/react-query'
import { AlertTriangle } from 'lucide-react'
import { EngagementDetails } from '@/components/engagement/EngagementDetails'
import { formatDate, formatDaysAgo } from '@/lib/dates'
import { contactWindowDays, fetchBeneficiaryEngagement } from '@/lib/engagement'
import type { BeneficiarySummary } from '@/lib/beneficiaryList'

export function EngagementTab({ beneficiary }: { beneficiary: BeneficiarySummary }) {
  const headingId = useId()
  const { data, isPending, isError } = useQuery({
    queryKey: ['beneficiary', beneficiary.id, 'engagement'],
    queryFn: () => fetchBeneficiaryEngagement(beneficiary),
  })

  return (
    <section aria-labelledby={headingId} className="space-y-4 rounded-xl border border-line bg-surface p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id={headingId} className="text-sm font-semibold text-ink">
            Engagement history
          </h2>
          <p className="text-sm text-ink-soft">Visits, calls and mentorship sessions with {beneficiary.name}, newest first.</p>
        </div>
        {data && data.rows.length > 0 && data.daysSinceContact !== null && (
          <p className="text-sm text-ink-soft">
            {data.rows.length} recorded · last contact {formatDaysAgo(data.daysSinceContact)}
          </p>
        )}
      </div>

      {isPending ? (
        <p className="text-sm text-ink-soft">Loading engagements…</p>
      ) : isError ? (
        <p className="text-sm text-danger">Engagements could not be loaded. Try again shortly.</p>
      ) : (
        <div className="animate-content-in space-y-4">
          {data.overdue && (
            <p className="flex items-center gap-2 rounded-lg bg-warning/10 px-3 py-2 text-xs text-ink">
              <AlertTriangle className="size-4 shrink-0 text-warning" aria-hidden="true" />
              {data.daysSinceContact === null
                ? `No contact recorded. Contact is due every ${contactWindowDays} days.`
                : `No contact in ${data.daysSinceContact} days. Contact is due every ${contactWindowDays} days.`}
            </p>
          )}
          {data.rows.length === 0 ? (
            <p className="py-6 text-center text-xs text-ink-soft">No engagements recorded for {beneficiary.name} yet.</p>
          ) : (
            <ol className="divide-y divide-line">
              {data.rows.map((r) => (
                <li key={r.id} className="flex flex-col gap-1 py-3 sm:flex-row sm:gap-6">
                  <time dateTime={r.date} className="shrink-0 text-xs font-medium tabular-nums text-ink sm:w-28">
                    {formatDate(r.date)}
                  </time>
                  <div className="min-w-0 space-y-1">
                    <EngagementDetails engagement={r} />
                  </div>
                </li>
              ))}
            </ol>
          )}
        </div>
      )}
    </section>
  )
}

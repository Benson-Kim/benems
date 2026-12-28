import { useId } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ArrowRight } from 'lucide-react'
import { BeneficiaryStatusBadge } from '@/components/beneficiary/BeneficiaryStatusBadge'
import { EngagementDetails } from '@/components/engagement/EngagementDetails'
import { formatDate, orgTodayIso } from '@/lib/dates'
import { errorText } from '@/lib/errors'
import { fetchBeneficiaryTimeline, type TimelineEvent } from '@/lib/timeline'
import type { StatusChange } from '@/lib/statusHistory'
import type { BeneficiarySummary } from '@/lib/beneficiaryList'

const markerStyles: Record<TimelineEvent['kind'], string> = {
  status: 'bg-action',
  activity: 'bg-warning',
  engagement: 'bg-ink-soft',
}

function StatusDetails({ change }: { change: StatusChange }) {
  return (
    <>
      <p className="flex flex-wrap items-center gap-2 text-sm font-medium text-ink">
        {change.from === null ? (
          'Enrolled as'
        ) : (
          <>
            Status changed<span className="sr-only"> from</span>
            <BeneficiaryStatusBadge status={change.from} />
            <ArrowRight aria-hidden className="size-4 text-ink-soft" />
            <span className="sr-only">to</span>
          </>
        )}
        <BeneficiaryStatusBadge status={change.to} />
      </p>
      <p className="text-xs text-ink-soft">
        Recorded by {change.staff}
        {change.recordedAt && orgTodayIso(new Date(change.recordedAt)) !== change.date && ` on ${formatDate(change.recordedAt)}`}
      </p>
      {change.note && <p className="text-xs text-ink-soft">{change.note}</p>}
    </>
  )
}

export function TimelineTab({ beneficiary }: { beneficiary: BeneficiarySummary }) {
  const headingId = useId()
  const { data, isPending, isError, error } = useQuery({
    queryKey: ['beneficiary', beneficiary.id, 'timeline'],
    queryFn: ({ signal }) => fetchBeneficiaryTimeline(beneficiary, signal),
  })

  return (
    <section aria-labelledby={headingId} className="space-y-4 rounded-xl border border-line bg-surface p-4">
      <div>
        <h2 id={headingId} className="text-sm font-semibold text-ink">
          Timeline
        </h2>
        <p className="text-sm text-ink-soft">Status changes, support actions, and engagements for {beneficiary.name}, newest first.</p>
      </div>

      {isPending ? (
        <p className="text-sm text-ink-soft">Loading timeline…</p>
      ) : isError ? (
        <p className="text-sm text-danger">{errorText(error, 'The timeline could not be loaded. Try again shortly.')}</p>
      ) : data.length === 0 ? (
        <p className="py-6 text-center text-xs text-ink-soft">Nothing recorded for {beneficiary.name} yet.</p>
      ) : (
        <ol>
          {data.map((event) => (
            <li key={event.id} className="group flex gap-4">
              <div aria-hidden className="flex flex-col items-center">
                <span className={`mt-1.5 size-2.5 shrink-0 rounded-full ${markerStyles[event.kind]}`} />
                <span className="w-px flex-1 bg-line group-last:hidden" />
              </div>
              <div className="min-w-0 flex-1 space-y-1 pb-5 group-last:pb-0">
                <time dateTime={event.date} className="block text-xs font-medium tabular-nums text-ink">
                  {formatDate(event.date)}
                </time>
                {event.kind === 'status' ? (
                  <StatusDetails change={event.change} />
                ) : event.kind === 'activity' ? (
                  <>
                    <p className="text-sm font-medium text-ink">{event.activity.title}</p>
                    <p className="text-xs text-ink-soft">Recorded by {event.activity.actor}</p>
                    {event.activity.detail && <p className="text-xs text-ink-soft">{event.activity.detail}</p>}
                  </>
                ) : (
                  <EngagementDetails engagement={event.engagement} />
                )}
              </div>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

import { useQuery } from '@tanstack/react-query'
import { ArrowRight } from 'lucide-react'
import { BeneficiaryStatusBadge } from '@/components/beneficiary/BeneficiaryStatusBadge'
import { EngagementDetails } from '@/components/engagement/EngagementDetails'
import { formatDate } from '@/lib/dates'
import { fetchBeneficiaryTimeline, type TimelineEvent } from '@/lib/timeline'
import type { StatusChange } from '@/lib/statusHistory'
import type { BeneficiarySummary } from '@/lib/beneficiaryList'

const markerStyles: Record<TimelineEvent['kind'], string> = {
  status: 'bg-action',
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
      <p className="text-sm text-ink-soft">Recorded by {change.staff}</p>
      {change.note && <p className="text-sm text-ink-soft">{change.note}</p>}
    </>
  )
}

export function TimelineTab({ beneficiary }: { beneficiary: BeneficiarySummary }) {
  const { data, isPending, isError } = useQuery({
    queryKey: ['beneficiary', beneficiary.id, 'timeline'],
    queryFn: () => fetchBeneficiaryTimeline(beneficiary),
  })

  return (
    <section aria-labelledby="timeline-heading" className="space-y-4 rounded-xl border border-line bg-surface p-5">
      <div>
        <h2 id="timeline-heading" className="text-lg font-semibold text-ink">
          Timeline
        </h2>
        <p className="text-sm text-ink-soft">Status changes and engagements for {beneficiary.name}, newest first.</p>
      </div>

      {isPending ? (
        <p className="text-sm text-ink-soft">Loading timeline…</p>
      ) : isError ? (
        <p className="text-sm text-danger">The timeline could not be loaded. Try again shortly.</p>
      ) : data.length === 0 ? (
        <p className="py-6 text-center text-sm text-ink-soft">Nothing recorded for {beneficiary.name} yet.</p>
      ) : (
        <ol>
          {data.map((event) => (
            <li key={event.id} className="group flex gap-4">
              <div aria-hidden className="flex flex-col items-center">
                <span className={`mt-1.5 size-2.5 shrink-0 rounded-full ${markerStyles[event.kind]}`} />
                <span className="w-px flex-1 bg-line group-last:hidden" />
              </div>
              <div className="min-w-0 flex-1 space-y-1 pb-5 group-last:pb-0">
                <time dateTime={event.date} className="block text-sm font-medium text-ink">
                  {formatDate(event.date)}
                </time>
                {event.kind === 'status' ? (
                  <StatusDetails change={event.change} />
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

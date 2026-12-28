import { useId, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, CheckCircle2, ChevronRight } from 'lucide-react'
import { EngagementDetails } from '@/components/engagement/EngagementDetails'
import { ProgressChange } from '@/components/education/ProgressChange'
import { ReportCardBadge } from '@/components/education/ReportCardBadge'
import { formatDate, formatDaysAgo } from '@/lib/dates'
import { currentTerm, type EducationProgressRow } from '@/lib/educationProgress'
import { fetchBeneficiaryOverview } from '@/lib/beneficiaryOverview'
import type { BeneficiaryEngagement } from '@/lib/engagement'
import { lastContactDay, type BeneficiarySummary } from '@/lib/beneficiaryList'
import { Button } from '@/components/ui/Button'
import { BeneficiaryRecords } from '@/components/beneficiary/BeneficiaryRecords'
import { isServerApiMode } from '@/lib/apiMode'
import { canReadEducationOf, listAcademicRecords, useEducationStoreVersion } from '@/lib/educationStore'
import { gradePointsText, positionText } from '@/lib/educationTypes'

interface Props {
  beneficiary: BeneficiarySummary
  onOpenTab: (tab: string) => void
}

interface CardProps {
  title: string
  actionLabel: string
  onAction: () => void
  children: ReactNode
}

function OverviewCard({ title, actionLabel, onAction, children }: CardProps) {
  const headingId = useId()
  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-3 rounded-xl border border-line bg-surface p-4">
      <div className="flex items-center justify-between gap-3">
        <h2 id={headingId} className="text-sm font-semibold text-ink">
          {title}
        </h2>
        <Button
          type="button"
          onClick={onAction} variant="link"
        >
          {actionLabel}
          <ChevronRight className="size-4" aria-hidden="true" />
        </Button>
      </div>
      {children}
    </section>
  )
}

function LatestResult({ progress, status }: { progress: EducationProgressRow | null; status: string }) {
  if (progress === null) return <p className="text-sm text-ink-soft">Results are not tracked for {status} beneficiaries.</p>
  if (progress.latest === null) return <p className="text-sm text-ink-soft">No results recorded yet.</p>

  return (
    <div className="space-y-3">
      <div>
        <p className="flex items-baseline gap-2">
          <span className="text-xl font-bold tracking-tight tabular-nums text-ink">{progress.latest.score}%</span>
          <span className="text-sm font-medium text-ink">Grade {progress.latest.grade}</span>
        </p>
        <p className="text-xs text-ink-soft">{progress.latest.term}</p>
      </div>
      <dl className="grid grid-cols-2 gap-3 text-xs">
        <div className="space-y-1">
          <dt className="text-ink-soft">Change</dt>
          <dd>
            <ProgressChange trend={progress.trend} change={progress.change} />
          </dd>
        </div>
        <div className="space-y-1">
          <dt className="text-ink-soft">{currentTerm} report card</dt>
          <dd>
            <ReportCardBadge state={progress.reportCard} />
          </dd>
        </div>
      </dl>
    </div>
  )
}

function LastContact({ engagement }: { engagement: BeneficiaryEngagement }) {
  const { lastContact, daysSinceContact, rows } = engagement
  if (lastContact === null || daysSinceContact === null) {
    return <p className="text-sm text-ink-soft">No contact recorded yet.</p>
  }
  const latest = rows.find((r) => r.successful !== false && r.date === lastContact)

  return (
    <div className="space-y-2 text-xs">
      <p className="text-ink">
        <time dateTime={lastContact} className="font-medium">
          {formatDate(lastContact)}
        </time>
        <span className="text-ink-soft"> · {formatDaysAgo(daysSinceContact)}</span>
      </p>
      {latest ? <EngagementDetails engagement={latest} /> : <p className="text-ink-soft">No details were logged for this contact.</p>}
      <p className="text-ink-soft">
        {rows.length} {rows.length === 1 ? 'engagement' : 'engagements'} recorded in total.
      </p>
    </div>
  )
}

function LatestTerm({ beneficiaryId }: Readonly<{ beneficiaryId: string }>) {
  useEducationStoreVersion()
  const latest = listAcademicRecords(beneficiaryId)
    .toSorted((a, b) => `${b.academicYear} ${b.term}`.localeCompare(`${a.academicYear} ${a.term}`))
    .at(0)
  if (!latest) return <p className="text-sm text-ink-soft">No results recorded yet.</p>
  return (
    <div>
      <p className="text-sm font-medium text-ink">Grade {latest.averageGrade}</p>
      <p className="text-xs text-ink-soft">
        {latest.term} {latest.academicYear} · {latest.level} · {gradePointsText(latest)} points · position {positionText(latest)}
      </p>
    </div>
  )
}

/** Only what the server records. It keeps no contact log or report cards, so nothing is said to be missing or overdue. */
function ServerOverview({ beneficiary, onOpenTab }: Readonly<Props>) {
  return (
    <div className="grid gap-6 md:grid-cols-2">
      {canReadEducationOf(beneficiary.id) && (
        <OverviewCard title="Latest result" actionLabel="Open Education" onAction={() => onOpenTab('education')}>
          <BeneficiaryRecords part="education" beneficiaryId={beneficiary.id}>
            <LatestTerm beneficiaryId={beneficiary.id} />
          </BeneficiaryRecords>
        </OverviewCard>
      )}
      <OverviewCard title="Last contact" actionLabel="Open Timeline" onAction={() => onOpenTab('timeline')}>
        <p className="text-sm text-ink">{lastContactDay(beneficiary)}</p>
      </OverviewCard>
    </div>
  )
}

export function OverviewTab(props: Readonly<Props>) {
  return isServerApiMode ? <ServerOverview {...props} /> : <DemoOverview {...props} />
}

function DemoOverview({ beneficiary, onOpenTab }: Readonly<Props>) {
  const attentionId = useId()
  const { data, isPending, isError } = useQuery({
    queryKey: ['beneficiary', beneficiary.id, 'overview'],
    queryFn: () => fetchBeneficiaryOverview(beneficiary),
  })

  if (isPending) return <p className="text-sm text-ink-soft">Loading overview…</p>
  if (isError) return <p className="text-sm text-danger">The overview could not be loaded. Try again shortly.</p>

  return (
    <div className="space-y-6">
      <section aria-labelledby={attentionId} className="space-y-3 rounded-xl border border-line bg-surface p-4">
        <h2 id={attentionId} className="text-sm font-semibold text-ink">
          Needs attention
        </h2>
        {data.attention.length === 0 ? (
          <p className="flex items-center gap-2 text-sm text-ink-soft">
            <CheckCircle2 className="size-4 shrink-0 text-success" aria-hidden="true" />
            Nothing needs attention for {beneficiary.name} right now.
          </p>
        ) : (
          <ul className="space-y-2">
            {data.attention.map((point) => (
              <li key={point} className="flex items-center gap-2 rounded-lg bg-warning/10 px-3 py-2 text-xs text-ink">
                <AlertTriangle className="size-4 shrink-0 text-warning" aria-hidden="true" />
                {point}
              </li>
            ))}
          </ul>
        )}
      </section>

      <div className="grid gap-6 md:grid-cols-2">
        <OverviewCard
          title="Latest result"
          actionLabel="Open Education"
          onAction={() => onOpenTab('education')}
        >
          <LatestResult progress={data.progress} status={beneficiary.status} />
        </OverviewCard>
        <OverviewCard
          title="Last contact"
          actionLabel="Open Engagement"
          onAction={() => onOpenTab('engagement')}
        >
          <LastContact engagement={data.engagement} />
        </OverviewCard>
      </div>
    </div>
  )
}

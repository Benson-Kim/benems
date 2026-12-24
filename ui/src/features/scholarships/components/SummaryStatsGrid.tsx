import { Award, CalendarRange, ClipboardList, Gavel } from 'lucide-react'
import { BarList } from '@/components/dashboard/BarList'
import { StatTile } from '@/components/dashboard/StatTile'
import { formatDate } from '@/lib/dates'
import type { ScholarshipSummary } from '../api/types'

const cycleHint = (cycle: ScholarshipSummary['open_cycle']) => {
  if (!cycle) return 'No cycle is taking applications'
  return cycle.closes_on ? `Closes ${formatDate(cycle.closes_on)}` : 'No closing date set'
}

export function SummaryStatsGrid({ summary }: Readonly<{ summary: ScholarshipSummary }>) {
  const total = summary.workload.reduce((total, row) => total + row.open_assignments, 0)
  return (
    <div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatTile label="Open cycle" value={summary.open_cycle?.label ?? 'None'} hint={cycleHint(summary.open_cycle)} icon={CalendarRange} />
        <StatTile label="In review" value={summary.in_review} hint="Submitted or under review" icon={ClipboardList} />
        <StatTile label="Decision ready" value={summary.decision_ready} hint="Recommendations and checklist complete" icon={Gavel} />
        <StatTile
          label="Active holders"
          value={summary.active_holders}
          hint={
            summary.active_incomplete_dates > 0
              ? `${summary.active_incomplete_dates} more with incomplete award dates`
              : `Award dates include ${formatDate(summary.as_of)}`
          }
          icon={Award}
        />
      </div>
      {summary.workload.length > 0 && (
        <BarList
          title="Open assignments, by reviewer"
          items={summary.workload.map((row) => ({ label: row.reviewer_name, count: row.open_assignments }))}
          total={total}
        />
      )}
    </div>
  )
}

import { useState } from 'react'
import { EyeOff } from 'lucide-react'
import { Select } from '@/components/ui/Select'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate } from '@/lib/dates'
import type { ShortlistItem, ShortlistPage } from '../api/rubricsApi'
import type { ScholarshipCycle } from '../api/types'
import { useCycleRubrics, useShortlist } from '../hooks/useRubrics'
import { failureOf } from '../model/errors'
import type { FactSpec, Parameter } from '../model/rubricTypes'
import { gateOutcomes, percent, plainLabel, reasonName } from '../model/rubricWords'
import { shortlistNotice } from '../model/viewModels'
import { LoadFailure, LoadMore } from './parts'
import { Labelled } from './ruleFields'
import { WritingPanel } from './WritingPanel'

export function BlindReviewBanner({ page }: Readonly<{ page: ShortlistPage }>) {
  const notices = shortlistNotice(page)
  if (notices.length === 0) return null
  return (
    <div role="note" className="flex items-start gap-2.5 rounded-lg bg-action/5 px-4 py-3.5 text-sm text-ink">
      <EyeOff className="mt-0.5 size-4 shrink-0 text-action" aria-hidden="true" />
      <div className="space-y-1">
        {notices.map((notice) => (
          <p key={notice}>{notice}</p>
        ))}
      </div>
    </div>
  )
}

interface RowProps {
  item: ShortlistItem
  facts: readonly FactSpec[]
  parameters: readonly Parameter[]
}

export function ShortlistRow({ item, facts, parameters }: Readonly<RowProps>) {
  return (
    <li className="space-y-2 rounded-lg border border-line p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-ink">
          {item.rank !== null && <span className="mr-2 tabular-nums">{item.rank}.</span>}
          {item.graduate_name}
        </h3>
        <span className="flex items-center gap-3 text-sm text-ink">
          <StatusPill {...gateOutcomes[item.outcome]} />
          <span className="font-semibold tabular-nums">{percent(item.total_score_bps)}</span>
        </span>
      </div>
      <p className="text-xs text-ink-soft">
        {item.reference_code}. Sent {formatDate(item.submitted_at)}. Judged {formatDate(item.evaluated_at)}.{!item.details_removed && ` Verified facts: ${item.verified_parameter_count} of ${item.parameter_scores.length}.`}
      </p>
      {item.reason_codes.length > 0 && <p className="text-xs text-ink">{item.reason_codes.map((code) => reasonName(code, facts)).join('; ')}</p>}
      {item.details_removed ? (
        <p className="text-xs text-ink-soft">The reasons and the points for each criterion were removed with this person’s data.</p>
      ) : (
        <details className="text-xs text-ink">
          <summary className="cursor-pointer text-action">How the score is made up</summary>
          <ul className="mt-2 space-y-1">
            {item.parameter_scores.map((score) => (
              <li key={score.param_id}>
                {plainLabel(parameters.find((one) => one.param_id === score.param_id)?.label ?? score.param_id)}: {percent(score.points_bps)} of a weight of {percent(score.weight_bps)}
                {score.reason_code === 'MISSING' && ', not known'}
              </li>
            ))}
          </ul>
        </details>
      )}
    </li>
  )
}

export function Shortlist({ cycle }: Readonly<{ cycle: ScholarshipCycle }>) {
  const { list, rows, first } = useShortlist(cycle.id)
  const rubrics = useCycleRubrics(cycle.id)
  if (list.isError) {
    return <LoadFailure message={failureOf(list.error, 'The shortlist could not be loaded. Try again shortly.').message} retry={list.refetch} busy={list.isFetching} />
  }
  if (!first) return <p className="text-sm text-ink-soft">Loading the shortlist…</p>
  const parameters = rubrics.data?.items.find((item) => item.id === cycle.active_rubric_version_id)?.parameters ?? []
  return (
    <div className="space-y-4">
      <BlindReviewBanner page={first} />
      {rows.length === 0 && <p className="text-sm text-ink-soft">There are no scores you can see in this cycle.</p>}
      <ol className="space-y-3">
        {rows.map((item) => (
          <ShortlistRow key={item.application_id} item={item} facts={rubrics.data?.facts ?? []} parameters={parameters} />
        ))}
      </ol>
      <LoadMore list={list} what="applications" />
    </div>
  )
}

export function ShortlistPanel({ cycles, onClose }: Readonly<{ cycles: readonly ScholarshipCycle[]; onClose: () => void }>) {
  const scored = cycles.filter((cycle) => cycle.active_rubric_version_id !== null)
  const [chosen, setChosen] = useState('')
  const cycle = scored.find((one) => one.id === chosen) ?? scored[0]
  return (
    <WritingPanel onClose={onClose} title="Shortlist" subtitle="A score helps people decide. It never decides for them." width="max-w-2xl">
      {cycle ? (
        <div className="space-y-4">
          <Labelled label="Scholarship cycle">
            <Select value={cycle.id} onChange={setChosen}>
              {scored.map((one) => (
                <option key={one.id} value={one.id}>
                  {one.label}
                </option>
              ))}
            </Select>
          </Labelled>
          <Shortlist key={cycle.id} cycle={cycle} />
        </div>
      ) : (
        <p className="text-sm text-ink-soft">No cycle has opened with scoring rules yet.</p>
      )}
    </WritingPanel>
  )
}

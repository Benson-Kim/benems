import { useEffect, useRef } from 'react'
import { Button } from '@/components/ui/Button'
import { SidePanel } from '@/components/ui/SidePanel'
import type { Count, PreviewBand, RubricPreview, SchoolBand } from '../api/rubricsApi'
import { useRulesPreview } from '../hooks/useRubrics'
import type { Rules } from '../model/rubricTypes'
import { ErrorNote, Section } from './parts'

const bands: Record<SchoolBand, string> = {
  NATIONAL: 'National schools',
  COUNTY: 'County and extra-county schools',
  SUB_COUNTY: 'Sub-county schools',
  OTHER: 'Other or not recorded',
}
const FIFTHS = ['0 to 20%', '20 to 40%', '40 to 60%', '60 to 80%', '80 to 100%']
const shown = (count: Count) => (count === null ? 'Hidden' : count.toLocaleString('en-GB'))

function Bar({ label, count, most }: Readonly<{ label: string; count: Count; most: number }>) {
  return (
    <li className="grid grid-cols-[6rem_minmax(0,1fr)_3.5rem] items-center gap-3 text-xs text-ink">
      <span>{label}</span>
      <span className="h-2 rounded-full bg-surface-muted" aria-hidden="true">
        {count !== null && count > 0 && <span className="block h-2 rounded-full bg-action" style={{ width: `${(count / most) * 100}%` }} />}
      </span>
      <span className={`text-right tabular-nums ${count === null ? 'text-ink-soft' : ''}`}>{shown(count)}</span>
    </li>
  )
}

function Band({ band, most }: Readonly<{ band: PreviewBand; most: number }>) {
  return (
    <Section title={bands[band.band]} aside={<span className="text-xs text-ink-soft">People: {shown(band.people)}</span>}>
      <p className="text-xs text-ink">
        Eligible: {shown(band.eligible)}. Needs checking: {shown(band.needs_verification)}. Not eligible: {shown(band.ineligible)}.
      </p>
      <ul aria-label="People by score" className="space-y-1.5">
        {band.scores.map((count, index) => (
          <Bar key={FIFTHS[index]} label={FIFTHS[index]} count={count} most={most} />
        ))}
      </ul>
    </Section>
  )
}

export function CohortHistogram({ preview }: Readonly<{ preview: RubricPreview }>) {
  const most = Math.max(1, ...preview.bands.flatMap((band) => band.scores.map((count) => count ?? 0)))
  return (
    <div className="space-y-4">
      <p className="text-sm text-ink">
        {preview.cohort === 'APPLICANTS' ? 'Tried on everyone who has applied in this cycle' : 'Nobody has applied yet, so this was tried on the graduates on record'}: {shown(preview.people)}.
        {preview.is_partial && ' The group is too large to try whole, so this covers part of it.'}
      </p>
      <p className="text-xs text-ink-soft">“Hidden” stands for a count that would tell about fewer than 5 people, or from which one could be worked out.</p>
      {preview.bands.map((band) => (
        <Band key={band.band} band={band} most={most} />
      ))}
    </div>
  )
}

interface Props {
  cycleId: string
  rules: Rules
  onClose: () => void
}

/** What unsaved rules would do, in counts by kind of school. No applicant is ever named here. */
export function CohortHistogramDrawer({ cycleId, rules, onClose }: Readonly<Props>) {
  const { preview, run, busy, error, modal } = useRulesPreview(cycleId)
  const hasStarted = useRef(false)
  useEffect(() => {
    // Each try is counted by the server, so the one this drawer opens with runs once.
    if (hasStarted.current) return
    hasStarted.current = true
    run(rules)
  }, [run, rules])
  return (
    <SidePanel
      open
      onClose={onClose}
      title="What these rules would do"
      subtitle="Counts only. Nothing is saved."
      width="max-w-xl"
      footer={
        <Button onClick={onClose}>Close</Button>
      }
    >
      <div className="space-y-4">
        <ErrorNote message={error} />
        {error && (
          <Button size="sm" disabled={busy} onClick={() => run(rules)}>
            Try again
          </Button>
        )}
        {busy && <p className="text-sm text-ink-soft">Trying the rules…</p>}
        {preview && <CohortHistogram preview={preview} />}
      </div>
      {modal}
    </SidePanel>
  )
}

import { useState } from 'react'
import { Button } from '@/components/ui/Button'
import { SidePanel } from '@/components/ui/SidePanel'
import { StatusPill } from '@/components/ui/StatusPill'
import { Checkbox } from '@/components/ui/Toggles'
import { formatDate } from '@/lib/dates'
import { labelClass } from '@/lib/formStyles'
import type { EligibilitySummary, PortalAccess, PortalApplication } from '../api/types'
import { useContest, useEligibility } from '../hooks/usePortalScholarships'
import { categories, contestStates, ownOutcomes, percent } from '../model/rubricWords'
import type { FactCategory } from '../model/rubricTypes'
import { longTextProblem, MAX_LONG_TEXT } from '../model/validation'
import { ErrorNote, LoadFailure, Section, TextField } from './parts'

interface Props {
  access: PortalAccess
  application: PortalApplication
  onClose: () => void
}

function ReconsiderationForm({ access, applicationId, evaluationId, reasons }: Readonly<{ access: PortalAccess; applicationId: string; evaluationId: string; reasons: readonly FactCategory[] }>) {
  const form = useContest(access, applicationId)
  const [about, setAbout] = useState<readonly FactCategory[]>([])
  const [statement, setStatement] = useState('')
  const submit = () => {
    const problem = longTextProblem(statement, 'what should be looked at again')
    if (problem) form.refuse(problem)
    else form.contest({ evaluation_id: evaluationId, reasons: [...about], statement: statement.trim() }, () => setStatement(''))
  }
  return (
    <form
      noValidate
      aria-label="Ask a person to look again"
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
    >
      <p className="text-sm text-ink">
        If you think this is wrong, ask a person to look at it again. Someone who has not worked on your application answers within 30 days.
      </p>
      <ErrorNote message={form.error} />
      <fieldset disabled={form.busy} className="space-y-3">
        {reasons.length > 0 && (
          <div role="group" aria-label="What is wrong?" className="space-y-2">
            <p className={labelClass}>What is wrong? Tick any that apply.</p>
            {reasons.map((reason) => (
              <Checkbox
                key={reason}
                label={categories[reason]}
                checked={about.includes(reason)}
                onChange={(e) => setAbout(e.target.checked ? [...about, reason] : about.filter((one) => one !== reason))}
              />
            ))}
          </div>
        )}
        <TextField
          label="What should we look at again?"
          hint="Only the people who answer requests read this."
          value={statement}
          onChange={setStatement}
          maxLength={MAX_LONG_TEXT}
          rows={5}
        />
      </fieldset>
      <div className="flex justify-end">
        <Button type="submit" variant="primary" disabled={form.busy}>
          {form.busy ? 'Sending…' : 'Send request'}
        </Button>
      </div>
      {form.modal}
    </form>
  )
}

export function Eligibility({ access, applicationId, summary }: Readonly<{ access: PortalAccess; applicationId: string; summary: EligibilitySummary }>) {
  if (!summary.outcome) return <p className="text-sm text-ink-soft">There is no result yet. One appears here after you send your application.</p>
  const { contest } = summary
  return (
    <div className="space-y-4">
      <Section title="Your result" aside={<StatusPill label={ownOutcomes[summary.outcome].label} tone={ownOutcomes[summary.outcome].tone} />}>
        <p className="text-sm text-ink">{ownOutcomes[summary.outcome].means}</p>
        {summary.details_removed && <p className="text-sm text-ink-soft">The reasons were removed with your personal data.</p>}
        {summary.reasons.length > 0 && (
          <>
            <p className="text-sm text-ink">It came from what we have recorded about:</p>
            <ul className="list-disc pl-5 text-sm text-ink">
              {summary.reasons.map((reason) => (
                <li key={reason}>{categories[reason]}</li>
              ))}
            </ul>
          </>
        )}
        {summary.evaluated_at && <p className="text-xs text-ink-soft">Worked out {formatDate(summary.evaluated_at)}. A person makes the final decision.</p>}
      </Section>
      <Section title="What counts in this cycle">
        <ul className="space-y-1 text-sm text-ink">
          {summary.criteria.map(({ category, weight_bps }) => (
            <li key={category} className="flex justify-between gap-3">
              <span>{categories[category]}</span>
              <span className="tabular-nums">{percent(weight_bps)}</span>
            </li>
          ))}
        </ul>
      </Section>
      {contest && (
        <Section title="Your request" aside={<StatusPill {...contestStates[contest.state]} />}>
          <p className="text-sm text-ink">
            Sent {formatDate(contest.submitted_at)}.{contest.state === 'open' && ` An answer is due by ${formatDate(contest.due_on)}.`}
          </p>
          {contest.resolution_note && <p className="text-sm wrap-break-word whitespace-pre-wrap text-ink">{contest.resolution_note}</p>}
        </Section>
      )}
      {summary.can_contest && summary.evaluation_id && !access.isPreview && (
        <Section title="Ask a person to look again">
          <ReconsiderationForm key={summary.evaluation_id} access={access} applicationId={applicationId} evaluationId={summary.evaluation_id} reasons={summary.reasons} />
        </Section>
      )}
    </div>
  )
}

export function PortalEligibilityDrawer({ access, application, onClose }: Readonly<Props>) {
  const query = useEligibility(application.id)
  return (
    <SidePanel
      open
      onClose={onClose}
      title="Your eligibility"
      subtitle={`${application.cycle_label}, ${application.reference_code}`}
      footer={<Button onClick={onClose}>Close</Button>}
    >
      {query.data ? (
        <Eligibility access={access} applicationId={application.id} summary={query.data} />
      ) : query.isError ? (
        <LoadFailure message="Your result could not be loaded. Try again shortly." retry={query.refetch} busy={query.isFetching} />
      ) : (
        <p className="text-sm text-ink-soft">Loading your result…</p>
      )}
    </SidePanel>
  )
}

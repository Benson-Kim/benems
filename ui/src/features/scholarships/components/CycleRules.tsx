import { useState } from 'react'
import { SavedNote } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate } from '@/lib/dates'
import type { CycleRubrics, RubricItem } from '../api/rubricsApi'
import type { ScholarshipCycle } from '../api/types'
import { useAsking } from '../hooks/useAsking'
import { useUnsaved } from '../hooks/panelActivity'
import { useCycleRubrics, useRulesWrite } from '../hooks/useRubrics'
import { assessmentProblem, blankRules, rulesProblem, settledRules } from '../model/rubricDrafts'
import type { Rules } from '../model/rubricTypes'
import { firstProblem } from '../model/validation'
import { openingConfirmation, whyNotOpen } from '../model/viewModels'
import { AssessmentField } from './AssessmentField'
import { CohortHistogramDrawer } from './CohortHistogramDrawer'
import { ConfirmDialog, ErrorNote, LoadFailure, RefusalNote, Section } from './parts'
import { RulesEditor } from './RulesEditor'
import { RulesView } from './RulesView'
import { RubricAmendments } from './RubricAmendments'
import { TryRules } from './TryRules'

interface BuilderProps {
  cycle: ScholarshipCycle
  found: CycleRubrics
  draft: RubricItem | null
}

/** What this person has written over the saved draft, and the version they wrote it over. */
interface Edits {
  rules: Rules
  reference: string
  over: number | undefined
}

function RubricBuilder({ cycle, found, draft }: Readonly<BuilderProps>) {
  const form = useRulesWrite(cycle)
  const { isAsking, ask, stopAsking } = useAsking(draft?.version ?? 0)
  const [edits, setEdits] = useState<Edits | null>(null)
  const [isTrying, setIsTrying] = useState(false)
  const [isSaved, setIsSaved] = useState(false)
  useUnsaved(edits !== null)
  const saved: Edits = {
    rules: draft ? { gates: draft.gates, parameters: draft.parameters } : blankRules(found.facts),
    reference: draft?.dpia_reference_code ?? '',
    over: draft?.version,
  }
  const { rules, reference, over } = edits ?? saved
  const isOutdated = edits !== null && edits.over !== draft?.version
  const change = (next: Partial<Edits>) => {
    form.clear()
    setIsSaved(false)
    setEdits({ rules, reference, over, ...next })
  }

  const save = () => {
    const problem = firstProblem(rulesProblem(rules, found.facts), assessmentProblem(reference, false))
    if (problem) form.refuse(problem)
    else form.saveDraft(over === undefined ? null : { version: over }, settledRules(rules), reference.trim(), () => {
        setEdits(null)
        setIsSaved(true)
      })
  }
  const tryOnPeople = () => {
    const problem = rulesProblem(rules, found.facts)
    if (problem) form.refuse(problem)
    else setIsTrying(true)
  }
  const refusal = whyNotOpen(draft, { hasEdits: edits !== null, hasConflict: found.has_conflict })

  return (
    <form
      noValidate
      aria-label={`Rules of ${cycle.label}`}
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault()
        save()
      }}
    >
      {isOutdated && (
        <div role="alert" className="space-y-2 rounded-lg bg-warning/10 px-3 py-2 text-sm text-ink">
          <p>Someone else saved these rules while you had them open. What you wrote is still here, but not saved.</p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" onClick={() => change({ over: draft?.version })}>
              Keep mine
            </Button>
            <Button size="sm" onClick={() => setEdits(null)}>
              Use the latest
            </Button>
          </div>
        </div>
      )}
      <fieldset disabled={form.busy} className="min-w-0 space-y-4">
        <RulesEditor rules={rules} facts={found.facts} onChange={(next) => change({ rules: next })} />
        <AssessmentField value={reference} onChange={(next) => change({ reference: next })} />
      </fieldset>
      {!isAsking && <ErrorNote message={form.error} />}
      <SavedNote message={isSaved ? 'The draft is saved. Nobody is judged by these rules until the cycle opens with them.' : null} />
      <div className="flex flex-wrap justify-end gap-2">
        {!found.has_conflict && <Button onClick={tryOnPeople}>See the effect on applicants</Button>}
        <Button type="submit" variant="primary" disabled={form.busy || isOutdated || (edits === null && draft !== null)}>
          {form.busy ? 'Saving…' : 'Save draft'}
        </Button>
      </div>
      <TryRules rules={rules} facts={found.facts} />
      <Section title="Open the cycle">
        {refusal ? (
          <RefusalNote>{refusal}</RefusalNote>
        ) : (
          <>
            <p className="text-sm text-ink-soft">Read the rules above first. You did not write them, so you can open the cycle with them.</p>
            <Button variant="primary" onClick={ask}>
              Open {cycle.label}
            </Button>
          </>
        )}
      </Section>
      <ConfirmDialog asking={isAsking ? openingConfirmation(cycle) : null} form={form} onClose={stopAsking} onConfirm={() => draft && form.open(draft, stopAsking)} />
      {isTrying && <CohortHistogramDrawer cycleId={cycle.id} rules={settledRules(rules)} onClose={() => setIsTrying(false)} />}
      {form.modal}
    </form>
  )
}

const statuses = { draft: 'Draft', frozen: 'In force', superseded: 'Replaced' } as const

/** The rules of one cycle: a draft to write, or the versions that have been in force and changes proposed to them. */
export function CycleRules({ cycle }: Readonly<{ cycle: ScholarshipCycle }>) {
  const query = useCycleRubrics(cycle.id)
  const found = query.data
  if (query.isError && !found) return <LoadFailure message="The rules could not be loaded." retry={query.refetch} busy={query.isFetching} />
  if (!found) return <p className="text-sm text-ink-soft">Loading rules…</p>
  if (cycle.state === 'DRAFT') {
    const draft = found.items.find((item) => item.status === 'draft') ?? null
    if (found.can_manage) return <RubricBuilder cycle={cycle} found={found} draft={draft} />
    return draft ? <RulesView rules={draft} facts={found.facts} /> : <p className="text-sm text-ink-soft">No rules have been written for this cycle yet.</p>
  }
  const inForce = found.items.find((item) => item.status === 'frozen')
  if (!inForce) {
    return <p className="text-sm text-ink-soft">This cycle opened before scoring rules were kept, so its applications have no scores.</p>
  }
  return (
    <div className="space-y-4">
      {found.items.map((item) => (
        <Section
          key={item.id}
          title={`Version ${item.version_number}`}
          aside={<StatusPill label={statuses[item.status]} tone={item.status === 'frozen' ? 'bg-success/10 text-success' : undefined} />}
        >
          <p className="text-xs text-ink-soft">
            {item.frozen_at ? `Settled ${formatDate(item.frozen_at)}. ` : ''}Assessment: {item.dpia_reference_code || 'none'}.
          </p>
          <RulesView rules={item} facts={found.facts} />
        </Section>
      ))}
      <RubricAmendments cycle={cycle} inForce={inForce} facts={found.facts} />
    </div>
  )
}

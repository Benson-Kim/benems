import { useState } from 'react'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate } from '@/lib/dates'
import type { AmendmentItem, Count, RubricItem } from '../api/rubricsApi'
import type { ScholarshipCycle } from '../api/types'
import { useAsking } from '../hooks/useAsking'
import { useCycleAmendments, useRulesWrite } from '../hooks/useRubrics'
import { amendmentProblem, settledRules } from '../model/rubricDrafts'
import type { FactSpec, Rules } from '../model/rubricTypes'
import { MAX_LONG_TEXT } from '../model/validation'
import { amendmentConfirmation } from '../model/viewModels'
import { AssessmentField } from './AssessmentField'
import { ConfirmDialog, ErrorNote, LoadFailure, RefusalNote, Section, TextField } from './parts'
import { RulesEditor } from './RulesEditor'
import { RulesView } from './RulesView'

const shown = (count: Count) => (count === null ? 'hidden' : String(count))

interface CardProps {
  cycle: ScholarshipCycle
  amendment: AmendmentItem
  facts: readonly FactSpec[]
  canManage: boolean
}

/** One proposed change, with what it would do. Approving it takes a second person. */
export function AmendmentCard({ cycle, amendment, facts, canManage }: Readonly<CardProps>) {
  const form = useRulesWrite(cycle)
  const { isAsking, ask, stopAsking } = useAsking(amendment.version)
  const { impact } = amendment
  const isWaiting = amendment.state === 'proposed'
  return (
    <Section
      title={`Change to version ${amendment.base_version_number}`}
      aside={<StatusPill label={isWaiting ? 'Waiting for approval' : 'Approved'} tone={isWaiting ? 'bg-warning/10 text-warning' : 'bg-success/10 text-success'} />}
    >
      <p className="text-xs text-ink-soft">
        Proposed by {amendment.proposed_by_name}, {formatDate(amendment.proposed_at)}.
        {amendment.approved_at && ` Approved by ${amendment.approved_by_name}, ${formatDate(amendment.approved_at)}.`} Assessment: {amendment.dpia_reference_code}.
      </p>
      <p className="text-sm wrap-break-word whitespace-pre-wrap text-ink">{amendment.board_justification}</p>
      <p className="text-sm text-ink">
        When it was proposed, of {shown(impact.evaluated)} applications: {shown(impact.newly_eligible)} would become eligible, {shown(impact.no_longer_eligible)} would no longer be,{' '}
        {shown(impact.score_raised)} would score higher and {shown(impact.score_lowered)} lower. Counts about fewer than 5 people are hidden.
      </p>
      <RulesView rules={amendment} facts={facts} />
      {!isAsking && <ErrorNote message={form.error} />}
      {isWaiting && amendment.can_approve && (
        <div className="flex justify-end">
          <Button
            variant="primary"
            onClick={() => {
              form.clear()
              ask()
            }}
          >
            Approve change
          </Button>
        </div>
      )}
      {isWaiting && canManage && !amendment.can_approve && <RefusalNote>You proposed this, so someone else has to approve it.</RefusalNote>}
      <ConfirmDialog asking={isAsking ? amendmentConfirmation(cycle) : null} form={form} onClose={stopAsking} onConfirm={() => form.approve(amendment, stopAsking)} />
      {form.modal}
    </Section>
  )
}

interface ProposeProps {
  cycle: ScholarshipCycle
  inForce: RubricItem
  facts: readonly FactSpec[]
  onDone: () => void
}

function ProposeForm({ cycle, inForce, facts, onDone }: Readonly<ProposeProps>) {
  const form = useRulesWrite(cycle)
  const [rules, setRules] = useState<Rules>({ gates: inForce.gates, parameters: inForce.parameters })
  const [reference, setReference] = useState('')
  const [justification, setJustification] = useState('')
  const submit = () => {
    const problem = amendmentProblem(rules, facts, reference, justification)
    if (problem) form.refuse(problem)
    else form.propose({ ...settledRules(rules), board_justification: justification.trim(), dpia_reference_code: reference.trim() }, onDone)
  }
  return (
    <form
      noValidate
      aria-label="Propose a change"
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
    >
      <fieldset disabled={form.busy} className="min-w-0 space-y-4">
        <RulesEditor rules={rules} facts={facts} onChange={setRules} />
        <AssessmentField value={reference} onChange={setReference} />
        <TextField
          label="Why the board wants this change"
          hint="Kept with the cycle. Do not name an applicant."
          value={justification}
          onChange={setJustification}
          maxLength={MAX_LONG_TEXT}
        />
      </fieldset>
      <ErrorNote message={form.error} />
      <div className="flex justify-end gap-2">
        <Button disabled={form.busy} onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={form.busy}>
          {form.busy ? 'Saving…' : 'Propose change'}
        </Button>
      </div>
      {form.modal}
    </form>
  )
}

interface Props {
  cycle: ScholarshipCycle
  inForce: RubricItem
  facts: readonly FactSpec[]
}

export function RubricAmendments({ cycle, inForce, facts }: Readonly<Props>) {
  const query = useCycleAmendments(cycle.id)
  const [isProposing, setIsProposing] = useState(false)
  const found = query.data
  if (query.isError && !found) return <LoadFailure message="Proposed changes could not be loaded." retry={query.refetch} busy={query.isFetching} />
  if (!found) return <p className="text-sm text-ink-soft">Loading proposed changes…</p>
  if (found.has_conflict) {
    return <RefusalNote>You have a conflict of interest with an application in this cycle, so changes to its rules are closed to you.</RefusalNote>
  }
  return (
    <div className="space-y-4">
      {found.can_manage && !isProposing && <Button onClick={() => setIsProposing(true)}>Propose a change</Button>}
      {isProposing && (
        <Section title="Propose a change">
          <ProposeForm key={inForce.id} cycle={cycle} inForce={inForce} facts={facts} onDone={() => setIsProposing(false)} />
        </Section>
      )}
      {found.items.map((amendment) => (
        <AmendmentCard key={amendment.id} cycle={cycle} amendment={amendment} facts={facts} canManage={found.can_manage} />
      ))}
    </div>
  )
}

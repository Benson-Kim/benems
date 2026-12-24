import { useState } from 'react'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate } from '@/lib/dates'
import { labelClass } from '@/lib/formStyles'
import type { ApplicationDetail, AssignmentItem, AssignmentList } from '../api/types'
import { useApplicationMutations } from '../hooks/useApplicationMutations'
import { useAsking } from '../hooks/useAsking'
import { assignmentStates } from '../model/enums'
import { MAX_REASON, reasonProblem } from '../model/validation'
import { assignOffer, canRemoveReviewer, conflictConfirmation } from '../model/viewModels'
import { ConfirmDialog, ErrorNote, Section, TextField } from './parts'

type Leaving = 'remove' | 'conflict'

const leavingWords: Record<Leaving, { open: string; label: string; hint: string }> = {
  remove: { open: 'Remove', label: 'Why are they being removed?', hint: 'Their recommendation stops counting. They can be assigned again, unless they could by then read a colleague’s recommendation.' },
  conflict: { open: 'Record a conflict', label: 'What is the conflict of interest?', hint: 'They lose access to this application and can never review or decide it.' },
}

export function LeaveForm({ detail, reviewer, kind, onDone }: Readonly<{ detail: ApplicationDetail; reviewer: AssignmentItem; kind: Leaving; onDone: () => void }>) {
  const form = useApplicationMutations(detail, 'change the reviewers')
  const [reason, setReason] = useState('')
  const { isAsking, ask, stopAsking } = useAsking(detail.version)
  const words = leavingWords[kind]
  const submit = () => {
    const problem = reasonProblem(reason)
    if (problem) form.refuse(problem)
    else if (kind === 'remove') form.changeReviewer({ action: 'REMOVE', reviewer_id: reviewer.reviewer_id, reason: reason.trim() }, onDone)
    else {
      form.clear()
      ask()
    }
  }
  return (
    <form
      noValidate
      aria-label={`${words.open}: ${reviewer.reviewer_name}`}
      className="mt-2 space-y-3 rounded-lg bg-surface-muted p-3"
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
    >
      {!isAsking && <ErrorNote message={form.error} />}
      <TextField label={words.label} hint={words.hint} value={reason} onChange={setReason} maxLength={MAX_REASON} rows={2} disabled={form.busy} />
      <div className="flex justify-end gap-2">
        <Button size="sm" disabled={form.busy} onClick={onDone}>
          Cancel
        </Button>
        <Button size="sm" type="submit" variant="danger" disabled={form.busy}>
          {form.busy ? 'Saving…' : words.open}
        </Button>
      </div>
      <ConfirmDialog
        asking={isAsking ? conflictConfirmation(reviewer.reviewer_name) : null}
        form={form}
        onClose={stopAsking}
        onConfirm={() => form.declareConflictFor({ id: reviewer.id, version: reviewer.version }, reason.trim(), onDone)}
      />
      {form.modal}
    </form>
  )
}

function AssignForm({ detail, eligible }: Readonly<{ detail: ApplicationDetail; eligible: AssignmentList['eligible_reviewers'] }>) {
  const form = useApplicationMutations(detail, 'change the reviewers')
  const [chosen, setChosen] = useState('')
  const reviewerId = eligible.some((person) => person.user_id === chosen) ? chosen : ''
  if (eligible.length === 0) {
    return <p className="text-sm text-ink-soft">Nobody else with review authority can be asked: they have a conflict of interest, are assigned already, or can read a recommendation made here.</p>
  }
  return (
    <form
      noValidate
      aria-label="Assign a reviewer"
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault()
        form.changeReviewer({ action: 'ASSIGN', reviewer_id: reviewerId }, () => setChosen(''))
      }}
    >
      <ErrorNote message={form.error} />
      <div className="flex items-end gap-2">
        <label className="block flex-1 space-y-1.5">
          <span className={labelClass}>Add a reviewer</span>
          <Select value={reviewerId} placeholder="Choose a reviewer" disabled={form.busy} onChange={setChosen}>
            {eligible.map((person) => (
              <option key={person.user_id} value={person.user_id}>
                {person.name}
              </option>
            ))}
          </Select>
        </label>
        <Button type="submit" disabled={form.busy || reviewerId === ''}>
          {form.busy ? 'Saving…' : 'Assign'}
        </Button>
      </div>
      {form.modal}
    </form>
  )
}

const reasonOf = (row: AssignmentItem) => {
  if (row.state === 'CONFLICT_DECLARED') return row.conflict_reason
  return row.state === 'REMOVED' ? row.removal_reason : ''
}

interface Props {
  detail: ApplicationDetail
  /** The signed-in person's permanent id. Names are never compared, because two people can share one. */
  userId: string
  eligible: AssignmentList['eligible_reviewers'] | undefined
}

export function ReviewerAssignmentsSection({ detail, userId, eligible }: Readonly<Props>) {
  const [leaving, setLeaving] = useState<{ id: string; kind: Leaving } | null>(null)
  return (
    <Section title="Reviewers">
      {detail.assignments.length === 0 && <p className="text-sm text-ink-soft">No reviewer is assigned yet.</p>}
      <ul className="space-y-3">
        {detail.assignments.map((row) => {
          const canRemove = row.state === 'ASSIGNED' && canRemoveReviewer(detail, row.reviewer_id, userId)
          return (
            <li key={row.id} className="text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-ink">
                  {row.reviewer_name}
                  {row.reviewer_id === userId && <span className="text-ink-soft"> (you)</span>}
                </span>
                <span className="flex flex-wrap items-center gap-2">
                  <StatusPill label={assignmentStates[row.state].label} tone={assignmentStates[row.state].tone} />
                  {canRemove &&
                    leaving?.id !== row.id &&
                    (['remove', 'conflict'] as const).map((kind) => (
                      <Button
                        key={kind}
                        size="sm"
                        aria-label={`${leavingWords[kind].open}: ${row.reviewer_name}`}
                        onClick={() => setLeaving({ id: row.id, kind })}
                      >
                        {leavingWords[kind].open}
                      </Button>
                    ))}
                </span>
              </div>
              <p className="text-xs break-words text-ink-soft">
                Assigned {formatDate(row.assigned_at)}
                {reasonOf(row) && ` · ${reasonOf(row)}`}
              </p>
              {canRemove && leaving?.id === row.id && (
                <LeaveForm key={leaving.kind} detail={detail} reviewer={row} kind={leaving.kind} onDone={() => setLeaving(null)} />
              )}
            </li>
          )
        })}
      </ul>
      {assignOffer(detail).allowed && eligible && <AssignForm detail={detail} eligible={eligible} />}
    </Section>
  )
}

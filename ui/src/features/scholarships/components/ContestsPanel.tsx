import { useState } from 'react'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { RadioGroup } from '@/components/ui/Toggles'
import { formatDate } from '@/lib/dates'
import type { ContestAnswer, ContestItem } from '../api/rubricsApi'
import { useContestAnswer, useContests } from '../hooks/useRubrics'
import { failureOf } from '../model/errors'
import { categories, contestStates, gateOutcomes } from '../model/rubricWords'
import { longTextProblem, MAX_LONG_TEXT } from '../model/validation'
import { ErrorNote, LoadFailure, LoadMore, TextField } from './parts'
import { WritingPanel } from './WritingPanel'

const outcomeLabels: Record<ContestAnswer['outcome'], string> = {
  reassessed: 'Judge the application again from its facts as they are now',
  upheld: 'Keep the result',
}

function AnswerForm({ contest }: Readonly<{ contest: ContestItem }>) {
  const form = useContestAnswer(contest)
  const [outcome, setOutcome] = useState<ContestAnswer['outcome']>('reassessed')
  const [note, setNote] = useState('')
  const submit = () => {
    const problem = longTextProblem(note, 'your answer')
    if (problem) form.refuse(problem)
    else form.answer({ outcome, note: note.trim() }, () => setNote(''))
  }
  return (
    <form
      noValidate
      aria-label={`Answer ${contest.graduate_name}`}
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
    >
      <ErrorNote message={form.error} />
      <RadioGroup
        name={`answer-${contest.id}`}
        legend="Your answer"
        options={['reassessed', 'upheld'] as const}
        optionLabel={(option) => outcomeLabels[option]}
        value={outcome}
        disabled={form.busy}
        onChange={setOutcome}
      />
      <TextField label="What you found" hint="The applicant reads this." value={note} onChange={setNote} maxLength={MAX_LONG_TEXT} disabled={form.busy} />
      <div className="flex justify-end">
        <Button type="submit" variant="primary" disabled={form.busy}>
          {form.busy ? 'Saving…' : 'Send answer'}
        </Button>
      </div>
      {form.modal}
    </form>
  )
}

export function ContestCard({ contest }: Readonly<{ contest: ContestItem }>) {
  return (
    <li className="space-y-3 rounded-lg border border-line p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-ink">
          {contest.graduate_name}, {contest.cycle_label}
        </h3>
        <StatusPill {...contestStates[contest.state]} />
      </div>
      <p className="text-xs text-ink-soft">
        {contest.reference_code}. Asked {formatDate(contest.submitted_at)}
        {contest.state === 'open' && `, answer by ${formatDate(contest.due_on)}`}.
      </p>
      <p className="text-xs text-ink">
        Result questioned: {gateOutcomes[contest.outcome].label.toLowerCase()}
        {contest.details_removed && ', about something that was removed with this person’s data'}
        {contest.reasons.length > 0 && `, about ${contest.reasons.map((reason) => categories[reason].toLowerCase()).join(', ')}`}.
      </p>
      <p className="text-sm wrap-break-word whitespace-pre-wrap text-ink">{contest.statement}</p>
      {contest.state === 'open' ? (
        <AnswerForm contest={contest} />
      ) : (
        <p className="text-sm wrap-break-word whitespace-pre-wrap text-ink-soft">Answer: {contest.resolution_note}</p>
      )}
    </li>
  )
}

/** Applicants' requests that a person look at their result again, for somebody who had no earlier part in the case. */
export function ContestsPanel({ onClose }: Readonly<{ onClose: () => void }>) {
  const { list, rows } = useContests()
  return (
    <WritingPanel
      onClose={onClose}
      title="Requests to look again"
      subtitle="Each is answered within 30 days, by someone who has not reviewed or decided the application."
      width="max-w-xl"
    >
      {list.isError ? (
        <LoadFailure message={failureOf(list.error, 'Requests could not be loaded. Try again shortly.').message} retry={list.refetch} busy={list.isFetching} />
      ) : list.isPending ? (
        <p className="text-sm text-ink-soft">Loading requests…</p>
      ) : (
        <div className="space-y-4">
          {rows.length === 0 && <p className="text-sm text-ink-soft">Nobody has asked for a result to be looked at again.</p>}
          <ul className="space-y-3">
            {rows.map((contest) => (
              <ContestCard key={contest.id} contest={contest} />
            ))}
          </ul>
          <LoadMore list={list} what="requests" />
        </div>
      )}
    </WritingPanel>
  )
}

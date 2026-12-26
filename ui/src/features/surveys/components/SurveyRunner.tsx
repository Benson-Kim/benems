import type { SubmitEvent } from 'react'
import { Button } from '@/components/ui/Button'
import { formatDate } from '@/lib/dates'
import type { OwnSurvey } from '../api/types'
import { useRespondent } from '../hooks/useRespondent'
import { AnswerForm } from './AnswerForm'
import { FileAnswer } from './FileAnswer'
import { ErrorNote } from './parts'
import { PrivacyNote } from './PrivacyNote'
import { SaveBanner } from './SaveBanner'

const listOf = (value: unknown) => (Array.isArray(value) ? (value as string[]) : [])

function goTo(id: string) {
  const field = document.getElementById(`question-${id}`)
  field?.scrollIntoView({ block: 'center' })
  field?.focus({ preventScroll: true })
}

export function SurveyRunner({ survey }: Readonly<{ survey: OwnSurvey }>) {
  const { typed, reading, saving, sending, showsProblems, change, send, saveNow, settle } = useRespondent(survey)
  const { shown, problems } = reading
  const left = Object.keys(problems).length
  const isLocked = sending.busy || saving.kind === 'closed' || saving.kind === 'elsewhere'

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    const first = shown.find(({ id }) => id in problems)
    if (first) goTo(first.id)
    void send()
  }

  return (
    <form noValidate onSubmit={submit} aria-busy={sending.busy || undefined} className="max-w-3xl space-y-4">
      <SaveBanner state={saving} onSave={saveNow} onSettle={settle} />
      <PrivacyNote mode={survey.mode} />
      {survey.definition.introduction && <p className="text-sm wrap-break-word whitespace-pre-wrap text-ink">{survey.definition.introduction}</p>}
      <AnswerForm
        reading={reading}
        typed={typed}
        showsProblems={showsProblems}
        disabled={isLocked}
        onChange={(id, value) => change(id, () => value)}
        files={(question) => (
          <FileAnswer surveyId={survey.id} question={question} chosen={listOf(typed[question.id])} disabled={isLocked} onChange={(update) => change(question.id, (current) => update(listOf(current)))} />
        )}
      />
      <ErrorNote message={sending.error} />
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" variant="primary" disabled={isLocked}>
          {sending.busy ? 'Sending…' : 'Send answers'}
        </Button>
        <p className="text-xs text-ink-soft">
          {showsProblems && left > 0 ? `${left} ${left === 1 ? 'question needs' : 'questions need'} attention. ` : ''}
          Open until {formatDate(survey.closes_on)}. Once sent, answers cannot be changed.
        </p>
      </div>
    </form>
  )
}

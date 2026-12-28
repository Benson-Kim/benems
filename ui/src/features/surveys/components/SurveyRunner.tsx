import type { SubmitEvent } from 'react'
import { Button } from '@/components/ui/Button'
import { formatDate } from '@/lib/dates'
import type { OwnSurvey } from '../api/types'
import { useRespondent } from '../hooks/useRespondent'
import { SURVEY_TOP, useSteps } from '../hooks/useSteps'
import { ActionBar } from './ActionBar'
import { AnswerForm } from './AnswerForm'
import { FileAnswer } from './FileAnswer'
import { Introduction } from './Introduction'
import { ErrorNote } from './parts'
import { PrivacyNote } from './PrivacyNote'
import { SaveBanner, SaveStatus } from './SaveBanner'
import { StepProgress } from './StepProgress'

const listOf = (value: unknown) => (Array.isArray(value) ? (value as string[]) : [])

export function SurveyRunner({ survey }: Readonly<{ survey: OwnSurvey }>) {
  const { typed, reading, saving, sending, showsProblems, change, send, saveNow, settle } = useRespondent(survey)
  const way = useSteps(survey.definition, reading, { resumes: Object.keys(survey.answers).length > 0 })
  const left = Object.keys(reading.problems).length
  const isLocked = sending.busy || saving.kind === 'closed' || saving.kind === 'elsewhere'

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (!way.isLast) {
      if (way.next()) saveNow()
      return
    }
    way.showProblem()
    void send()
  }

  return (
    <form id={SURVEY_TOP} noValidate onSubmit={submit} aria-busy={sending.busy || undefined} className="max-w-3xl space-y-4">
      {/* The page scrolls inside its own padding, so the negative offset is what brings this to the very top */}
      <div className="sticky -top-4 z-10 space-y-2 bg-surface-muted py-2 empty:hidden sm:-top-6">
        <StepProgress {...way} />
        <SaveBanner state={saving} onSave={saveNow} onSettle={settle} />
      </div>
      {way.index === 0 && (
        <>
          <PrivacyNote mode={survey.mode} />
          <Introduction text={survey.definition.introduction} />
        </>
      )}
      <AnswerForm
        reading={reading}
        questions={way.current.questions}
        typed={typed}
        showsProblems={showsProblems || way.isTried}
        disabled={isLocked}
        onChange={(id, value) => change(id, () => value)}
        files={(question) => (
          <FileAnswer surveyId={survey.id} question={question} chosen={listOf(typed[question.id])} disabled={isLocked} onChange={(update) => change(question.id, (current) => update(listOf(current)))} />
        )}
      />
      <ErrorNote message={sending.error} />
      {way.isLast && (
        <p className="text-xs text-ink-soft">
          {showsProblems && left > 0 ? `${left} ${left === 1 ? 'question needs' : 'questions need'} attention. ` : ''}
          Open until {formatDate(survey.closes_on)}. Once sent, answers cannot be changed.
        </p>
      )}
      <ActionBar offset="-bottom-4 sm:-bottom-6" onBack={way.index > 0 ? () => way.goTo(way.index - 1) : undefined} status={Object.keys(typed).length > 0 && <SaveStatus state={saving} />}>
        <Button disabled={isLocked || saving.kind !== 'unsaved'} onClick={saveNow}>
          Save draft
        </Button>
        <Button type="submit" variant="primary" disabled={isLocked}>
          {!way.isLast ? 'Next' : sending.busy ? 'Sending…' : 'Send answers'}
        </Button>
      </ActionBar>
    </form>
  )
}

import { useEffect, useRef, useState, type SubmitEvent } from 'react'
import { LeaveDialog } from '@/components/records/LeaveDialog'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { Button } from '@/components/ui/Button'
import { formatDate } from '@/lib/dates'
import type { OwnSurvey } from '../api/types'
import { useDeliberatePress } from '../hooks/useDeliberatePress'
import { useLeaveGuard } from '../hooks/useLeaveGuard'
import { useRespondent } from '../hooks/useRespondent'
import { SURVEY_TOP, useSteps } from '../hooks/useSteps'
import { confirmSend } from '../model/confirmations'
import { ActionBar } from './ActionBar'
import { AnswerForm } from './AnswerForm'
import { thumbClass } from './choiceStyles'
import { FileAnswer } from './FileAnswer'
import { Introduction } from './Introduction'
import { ErrorNote } from './parts'
import { PrivacyNote } from './PrivacyNote'
import { SaveBanner, SaveStatus } from './SaveBanner'
import { StepProgress } from './StepProgress'

const listOf = (value: unknown) => (Array.isArray(value) ? (value as string[]) : [])

export function SurveyRunner({ survey }: Readonly<{ survey: OwnSurvey }>) {
  const { typed, reading, saving, sending, isAddingFile, expectFile, change, send, clearError, saveNow, settle } = useRespondent(survey)
  const way = useSteps(survey.definition, reading, { resumes: Object.keys(survey.answers).length > 0 })
  const left = Object.keys(reading.problems).length
  const [isAsking, setIsAsking] = useState(false)
  // The same button goes on and sends, and the question before sending opens over it
  const isMeant = useDeliberatePress(`${way.current.key} ${way.isLast} ${isAsking}`)
  const isOutdated = saving.kind === 'closed' || saving.kind === 'elsewhere'
  const isLocked = sending.busy || isOutdated
  // What to do about it stands on the page, which the question covers
  if (isAsking && isOutdated && !sending.busy) setIsAsking(false)
  const banner = useRef<HTMLDivElement>(null)
  const wasAsking = useRef(false)
  // The button that opened the question is switched off by then, so the focus has nowhere to go back to
  useEffect(() => {
    if (wasAsking.current && !isAsking && isOutdated) banner.current?.focus({ preventScroll: true })
    wasAsking.current = isAsking
  }, [isAsking, isOutdated])
  const guard = useLeaveGuard(isAddingFile)
  if (guard.isAsking && !isAddingFile) guard.stay()

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (isAddingFile) return
    if (!way.isLast) {
      if (way.next()) saveNow()
      return
    }
    if (way.showProblem()) return
    clearError()
    saveNow()
    setIsAsking(true)
  }
  const confirm = () => {
    if (!isMeant(performance.now(), { isFinal: true })) return
    // A date can stop being valid at midnight, while the question is open
    if (way.showProblem()) setIsAsking(false)
    else void send()
  }

  return (
    <form id={SURVEY_TOP} noValidate onSubmit={submit} aria-busy={sending.busy || undefined} className="max-w-3xl space-y-4">
      {/* The page scrolls inside its own padding, so the negative offset is what brings this to the very top */}
      <div className="-top-4 z-10 space-y-2 bg-surface-muted py-2 empty:hidden sm:-top-6 tall:sticky">
        <StepProgress {...way} isHeld={isAddingFile} />
        <SaveBanner ref={banner} state={saving} onSave={saveNow} onSettle={settle} />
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
        showsProblems={way.isTried}
        disabled={isLocked}
        onChange={(id, value) => change(id, () => value)}
        files={(question) => (
          <FileAnswer surveyId={survey.id} question={question} chosen={listOf(typed[question.id])} disabled={isLocked} onChange={(update) => change(question.id, (current) => update(listOf(current)))} expectFile={expectFile} />
        )}
      />
      <ErrorNote message={isAsking ? null : sending.error} />
      {way.isLast && (
        <p className="text-xs text-ink-soft">
          {way.isTried && left > 0 ? `${left} ${left === 1 ? 'question needs' : 'questions need'} attention. ` : ''}
          Open until {formatDate(survey.closes_on)}. Once sent, answers cannot be changed.
        </p>
      )}
      <ActionBar
        offset="-bottom-4 sm:-bottom-6"
        onBack={way.index > 0 ? () => way.goTo(way.index - 1) : undefined}
        isHeld={isAddingFile}
        status={isAddingFile ? <span role="status">Your file is still being added. You can go on when it is ready.</span> : Object.keys(typed).length > 0 && <SaveStatus state={saving} />}
      >
        <Button className={thumbClass} disabled={isLocked || saving.kind !== 'unsaved'} onClick={saveNow}>
          Save draft
        </Button>
        <Button type="submit" variant="primary" className={thumbClass} disabled={isLocked || isAddingFile} onClick={(e) => !isMeant(e.timeStamp) && e.preventDefault()}>
          {!way.isLast ? 'Next' : sending.busy ? 'Sending…' : 'Send answers'}
        </Button>
      </ActionBar>
      <ConfirmActionDialog
        asking={isAsking ? confirmSend(formatDate(survey.closes_on)) : null}
        form={{ ...sending, isOutdated }}
        onConfirm={confirm}
        onClose={() => isMeant(performance.now()) && setIsAsking(false)}
      />
      <LeaveDialog open={guard.isAsking} title="Leave without your file?" loses="Your file is still being added. If you leave now, it will not be part of your answers." onStay={guard.stay} onLeave={guard.leave} />
    </form>
  )
}

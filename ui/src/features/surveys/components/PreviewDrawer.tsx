import { useMemo, useState } from 'react'
import { Button } from '@/components/ui/Button'
import { SidePanel } from '@/components/ui/SidePanel'
import { orgTodayIso } from '@/lib/dates'
import type { Answers, Definition } from '../api/types'
import { useFigures } from '../hooks/queries'
import { readAnswers } from '../model/answers'
import { withFigures } from '../model/figures'
import { SURVEY_TOP, useSteps } from '../hooks/useSteps'
import { ActionBar } from './ActionBar'
import { AnswerForm } from './AnswerForm'
import { thumbClass } from './choiceStyles'
import { FiguresNote } from './FiguresNote'
import { Introduction } from './Introduction'
import { StepProgress } from './StepProgress'

function Trial({ definition }: Readonly<{ definition: Definition }>) {
  const [typed, setTyped] = useState<Answers>({})
  const reading = useMemo(() => readAnswers(definition, typed, orgTodayIso()), [definition, typed])
  const way = useSteps(definition, reading, { isFree: true })
  const hasSteps = way.steps.length > 1
  return (
    <div id={SURVEY_TOP} className="space-y-4">
      {hasSteps && (
        <div className="-top-5 z-10 bg-surface py-2 tall:sticky">
          <StepProgress {...way} />
        </div>
      )}
      {way.index === 0 && <Introduction text={definition.introduction} />}
      <AnswerForm
        reading={reading}
        questions={way.current.questions}
        typed={typed}
        showsProblems={hasSteps ? way.isTried : Object.keys(typed).length > 0}
        onChange={(id, value) => setTyped((current) => ({ ...current, [id]: value }))}
        files={() => <p className="text-sm text-ink-soft">People attach their files here.</p>}
      />
      {hasSteps && (
        <ActionBar offset="-bottom-5" onBack={way.index > 0 ? () => way.goTo(way.index - 1) : undefined}>
          {way.isLast ? (
            <p className="py-2 text-xs text-ink-soft">People send their answers here.</p>
          ) : (
            <Button variant="primary" className={thumbClass} onClick={() => way.next()}>
              Next
            </Button>
          )}
        </ActionBar>
      )}
    </div>
  )
}

/** The survey as the people answering it see it. Nothing entered here is kept or sent. */
export function PreviewDrawer({ definition: written, onClose }: Readonly<{ definition: Definition; onClose: () => void }>) {
  const [trial, setTrial] = useState(1)
  const { data: figures, isError, isFetching, refetch } = useFigures()
  const definition = useMemo(() => withFigures(written, figures ?? []), [written, figures])
  return (
    <SidePanel
      open
      width="max-w-2xl"
      onClose={onClose}
      title={definition.title}
      subtitle="A preview. Nothing you enter here is kept."
      footer={
        <>
          <Button onClick={() => setTrial(trial + 1)}>Start over</Button>
          <Button variant="primary" onClick={onClose}>
            Close
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <FiguresNote definition={written} figures={figures} failed={isError} busy={isFetching} retry={refetch} />
        <Trial key={trial} definition={definition} />
      </div>
    </SidePanel>
  )
}

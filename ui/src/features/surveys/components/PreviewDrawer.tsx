import { useMemo, useState } from 'react'
import { Button } from '@/components/ui/Button'
import { SidePanel } from '@/components/ui/SidePanel'
import { orgTodayIso } from '@/lib/dates'
import type { Answers, Definition } from '../api/types'
import { useFigures } from '../hooks/queries'
import { readAnswers } from '../model/answers'
import { withFigures } from '../model/figures'
import { AnswerForm } from './AnswerForm'
import { FiguresNote } from './FiguresNote'

/** The survey as the people answering it see it. Nothing entered here is kept or sent. */
export function PreviewDrawer({ definition: written, onClose }: Readonly<{ definition: Definition; onClose: () => void }>) {
  const [typed, setTyped] = useState<Answers>({})
  const { data: figures, isError, isFetching, refetch } = useFigures()
  const definition = useMemo(() => withFigures(written, figures ?? []), [written, figures])
  const reading = useMemo(() => readAnswers(definition, typed, orgTodayIso()), [definition, typed])
  return (
    <SidePanel
      open
      width="max-w-2xl"
      onClose={onClose}
      title={definition.title}
      subtitle="A preview. Nothing you enter here is kept."
      footer={
        <>
          <Button onClick={() => setTyped({})}>Start over</Button>
          <Button variant="primary" onClick={onClose}>
            Close
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <FiguresNote definition={written} figures={figures} failed={isError} busy={isFetching} retry={refetch} />
        {definition.introduction && <p className="text-sm wrap-break-word whitespace-pre-wrap text-ink">{definition.introduction}</p>}
        <AnswerForm
          reading={reading}
          typed={typed}
          showsProblems={Object.keys(typed).length > 0}
          onChange={(id, value) => setTyped((current) => ({ ...current, [id]: value }))}
          files={() => <p className="text-sm text-ink-soft">People attach their files here.</p>}
        />
      </div>
    </SidePanel>
  )
}

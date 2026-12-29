import { useMemo, useState } from 'react'
import type { Condition, Definition, Instrument, Question } from '../api/types'
import { withChanged, withCondition, withNew, without } from '../model/drafts'
import { shapeProblems } from '../model/logic'
import { moved, withoutStep, withStep, withStepTitle } from '../model/steps'

/** The survey as it is being edited, beside the version of the record it started from. */
export function useBuilder(instrument: Instrument, saved: Definition) {
  const [base, setBase] = useState({ version: instrument.version, definition: saved })
  const [definition, setDefinition] = useState(saved)
  return {
    definition,
    /** The record's version when this text was loaded or last saved, for the next save to name. */
    version: base.version,
    isDirty: definition !== base.definition,
    problems: useMemo(() => shapeProblems(definition), [definition]),
    describe: (change: Partial<Pick<Definition, 'title' | 'introduction'>>) => setDefinition((current) => ({ ...current, ...change })),
    add: (question: Question, condition: Condition | null = null) =>
      setDefinition((current) => {
        const next = withNew(current, question)
        return condition ? withCondition(next, next.questions[next.questions.length - 1].id, condition) : next
      }),
    change: (question: Question, condition: Condition | null) => setDefinition((current) => withCondition(withChanged(current, question), question.id, condition)),
    remove: (id: string) => setDefinition((current) => without(current, id)),
    startStep: (id: string) => setDefinition((current) => withStep(current, id)),
    nameStep: (id: string, title: string) => setDefinition((current) => withStepTitle(current, id, title)),
    joinStep: (id: string) => setDefinition((current) => withoutStep(current, id)),
    move: (id: string, by: -1 | 1) => setDefinition((current) => moved(current, id, by)),
    /** The server now holds what was sent. Anything edited meanwhile is still unsaved. */
    markSaved: (record: Instrument, sent: Definition) => setBase({ version: record.version, definition: sent }),
  }
}

export type BuilderState = ReturnType<typeof useBuilder>

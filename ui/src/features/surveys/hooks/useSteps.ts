import { useEffect, useMemo, useState } from 'react'
import type { Definition } from '../api/types'
import type { Reading } from '../model/answers'
import { shownSteps } from '../model/steps'

export const STEP_HEADING = 'survey-step'
/** Where the page goes back to when a step opens. The heading itself stays in view, so it cannot be scrolled to. */
export const SURVEY_TOP = 'survey-top'
const questionField = (id: string) => `question-${id}`

function show(id: string) {
  const target = document.getElementById(id)
  if (id === STEP_HEADING) document.getElementById(SURVEY_TOP)?.scrollIntoView({ block: 'start' })
  else target?.scrollIntoView({ block: 'center' })
  target?.focus({ preventScroll: true })
}

interface Options {
  /** Opens at the first step that still needs an answer, for somebody coming back to the survey. */
  resumes?: boolean
  /** Lets people look at every step without answering, as in a preview. */
  isFree?: boolean
}

/** Which step of a survey is on the page, and the way through them. */
export function useSteps(definition: Definition, { shown, problems }: Reading, { resumes = false, isFree = false }: Options = {}) {
  const steps = useMemo(() => shownSteps(definition, shown), [definition, shown])
  const firstOpen = steps.findIndex(({ questions }) => questions.some(({ id }) => id in problems))
  /** The furthest step that can be opened: everything before it is answered. */
  const reach = isFree || firstOpen < 0 ? steps.length - 1 : firstOpen
  /** The step on the page, and what to bring into view on it. */
  const [place, setPlace] = useState<{ key: string; target: string | null }>(() => ({ key: (resumes ? steps[reach] : steps[0]).key, target: null }))
  const [tried, setTried] = useState<ReadonlySet<string>>(new Set())
  const index = Math.max(
    steps.findIndex(({ key }) => key === place.key),
    0,
  )
  const current = steps[index]

  // Only once the page is drawn: a dialog that closes at the same time gives the focus back first
  useEffect(() => {
    if (place.target) show(place.target)
  }, [place])

  const open = (key: string, target: string) => setPlace({ key, target })

  return {
    steps,
    index,
    current,
    reach,
    isLast: index === steps.length - 1,
    /** Whether to say what is wrong here. Nobody is told off for questions they have not tried to pass. */
    isTried: tried.has(current.key),
    goTo: (place: number) => open(steps[place].key, STEP_HEADING),
    /** Goes on, or to what still needs an answer on this step. Tells whether it went on. */
    next: (): boolean => {
      const missing = current.questions.find(({ id }) => id in problems)
      if (missing) setTried((before) => new Set(before).add(current.key))
      if (missing && !isFree) {
        show(questionField(missing.id))
        return false
      }
      open(steps[index + 1].key, STEP_HEADING)
      return true
    },
    /** Shows the first question that stops the survey from being sent, whichever step it is on, and tells whether there is one. A step that only appears later has not been tried. */
    showProblem: (): boolean => {
      const missing = shown.find(({ id }) => id in problems)
      const step = missing && steps.find(({ questions }) => questions.some(({ id }) => id === missing.id))
      if (!step) return false
      setTried((before) => new Set([...before, ...steps.map(({ key }) => key)]))
      open(step.key, questionField(missing.id))
      return true
    },
  }
}

export type StepsState = ReturnType<typeof useSteps>

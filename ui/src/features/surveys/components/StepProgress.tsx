import { STEP_HEADING, type StepsState } from '../hooks/useSteps'

interface Props extends Pick<StepsState, 'steps' | 'index' | 'current' | 'reach' | 'goTo'> {
  /** While leaving the questions on the page would lose something. */
  isHeld?: boolean
}

/** Where somebody is in a survey with steps, and the way back to the steps they have done. */
export function StepProgress({ steps, index, current, reach, goTo, isHeld = false }: Readonly<Props>) {
  if (steps.length < 2) return null
  return (
    <nav aria-label="Steps of the survey" className="space-y-2">
      <h2 id={STEP_HEADING} tabIndex={-1} className="text-sm font-semibold wrap-break-word text-ink outline-none">
        <span className="font-normal text-ink-soft">
          Step {index + 1} of {steps.length}:{' '}
        </span>
        {current.title}
      </h2>
      <ol className="flex flex-wrap gap-x-1.5">
        {steps.map(({ key, title }, place) => (
          <li key={key} className="min-w-6 flex-1">
            <button
              type="button"
              aria-current={place === index ? 'step' : undefined}
              aria-label={`Step ${place + 1}: ${title}`}
              title={title}
              disabled={isHeld || place > reach}
              onClick={() => goTo(place)}
              className="group flex min-h-6 w-full cursor-pointer items-center disabled:cursor-not-allowed"
            >
              <span className="h-1.5 w-full overflow-hidden rounded-full bg-line">
                <span
                  className={`block size-full origin-left rounded-full bg-action transition duration-300 ${place <= index ? '' : 'scale-x-0'} ${place === index ? '' : 'group-enabled:group-hover:bg-action-hover'}`}
                />
              </span>
            </button>
          </li>
        ))}
      </ol>
    </nav>
  )
}

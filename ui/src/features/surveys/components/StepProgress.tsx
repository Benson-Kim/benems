import { STEP_HEADING, type StepsState } from '../hooks/useSteps'

/** Where somebody is in a survey with steps, and the way back to the steps they have done. */
export function StepProgress({ steps, index, current, reach, goTo }: Readonly<Pick<StepsState, 'steps' | 'index' | 'current' | 'reach' | 'goTo'>>) {
  if (steps.length < 2) return null
  return (
    <nav aria-label="Steps of the survey" className="space-y-2">
      <h2 id={STEP_HEADING} tabIndex={-1} className="text-sm font-semibold wrap-break-word text-ink outline-none">
        <span className="font-normal text-ink-soft">
          Step {index + 1} of {steps.length}:{' '}
        </span>
        {current.title}
      </h2>
      <ol className="flex gap-1.5">
        {steps.map(({ key, title }, place) => (
          <li key={key} className="min-w-0 flex-1">
            <button
              type="button"
              aria-current={place === index ? 'step' : undefined}
              aria-label={`Step ${place + 1}: ${title}`}
              title={title}
              disabled={place > reach}
              onClick={() => goTo(place)}
              className="group block w-full cursor-pointer py-2 disabled:cursor-not-allowed"
            >
              <span className={`block h-1.5 rounded-full transition-colors ${place <= index ? 'bg-action' : 'bg-line'} ${place === index ? '' : 'group-enabled:group-hover:bg-action-hover'}`} />
            </button>
          </li>
        ))}
      </ol>
    </nav>
  )
}

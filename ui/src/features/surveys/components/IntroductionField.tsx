import { lazy, Suspense, type ComponentProps } from 'react'
import { ErrorNote } from './parts'

const NotLoaded = () => <ErrorNote message="The editor of the introduction could not be loaded. Save your draft, then reload the page." />

// Large, and only of use to somebody who writes surveys
const IntroductionEditor = lazy(() => import('./IntroductionEditor').catch(() => ({ default: NotLoaded })))

export function IntroductionField(props: Readonly<ComponentProps<typeof IntroductionEditor>>) {
  return (
    <Suspense fallback={<p className="text-sm text-ink-soft">Loading the introduction…</p>}>
      <IntroductionEditor {...props} />
    </Suspense>
  )
}

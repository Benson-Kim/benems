import type { ReactNode } from 'react'
import { Button } from '@/components/ui/Button'
import type { SaveState } from '../hooks/autosave'

interface Props {
  state: SaveState
  onSave: () => void
  onSettle: (keep: 'mine' | 'theirs') => void
}

const WARNING = 'border-warning/40 bg-warning/10 text-ink'
const QUIET = 'border-line bg-surface text-ink-soft'

/** Where the answers are now. It stays in view, because an unsaved answer is lost with the tab. */
export function SaveBanner({ state, onSave, onSettle }: Readonly<Props>) {
  switch (state.kind) {
    case 'saved':
      return <Banner tone={QUIET}>Everything so far is saved.</Banner>
    case 'saving':
      return <Banner tone={QUIET}>Saving…</Banner>
    case 'unsaved':
      return (
        <Banner tone={QUIET}>
          Not saved yet. This happens by itself within a minute.
          <Button size="sm" onClick={onSave}>
            Save now
          </Button>
        </Banner>
      )
    case 'offline':
      return (
        <Banner tone={WARNING}>
          <strong>Offline — keep tab open to sync.</strong> Your latest answers are only on this page until you are connected again.
          <Button size="sm" onClick={onSave}>
            Try now
          </Button>
        </Banner>
      )
    case 'waiting':
      return <Banner tone={WARNING}>The server is busy. Keep this tab open: your answers are saved in a few minutes.</Banner>
    case 'elsewhere':
      return (
        <Banner tone={WARNING} isAlert>
          You also answered this survey in another tab or on another device. Which answers should be kept?
          <Button size="sm" onClick={() => onSettle('mine')}>
            Those on this page
          </Button>
          <Button size="sm" onClick={() => onSettle('theirs')}>
            The other ones
          </Button>
        </Banner>
      )
    case 'closed':
    case 'refused':
      return (
        <Banner tone="border-danger/40 bg-danger/10 text-danger" isAlert>
          {state.message}
        </Banner>
      )
  }
}

function Banner({ tone, isAlert = false, children }: Readonly<{ tone: string; isAlert?: boolean; children: ReactNode }>) {
  return (
    // The page scrolls inside its own padding, so the negative offset is what brings this to the very top
    <div className="sticky -top-4 z-10 rounded-xl bg-surface sm:-top-6">
      <div role={isAlert ? 'alert' : 'status'} className={`flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border px-4 py-2.5 text-sm ${tone}`}>
        {children}
      </div>
    </div>
  )
}

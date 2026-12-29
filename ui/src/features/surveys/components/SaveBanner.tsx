import type { ReactNode, Ref } from 'react'
import { Button } from '@/components/ui/Button'
import type { SaveState } from '../hooks/autosave'

interface Props {
  state: SaveState
  onSave: () => void
  onSettle: (keep: 'mine' | 'theirs') => void
  /** The banner itself, which can take the focus. */
  ref?: Ref<HTMLDivElement>
}

const WARNING = 'border-warning/40 bg-warning/10 text-ink'
const QUIET = { saved: 'Draft saved', saving: 'Saving…', unsaved: 'Not saved yet. This happens by itself within a minute.' }

/** Where the answers are while all is well. */
export function SaveStatus({ state }: Readonly<{ state: SaveState }>) {
  return <span role="status">{state.kind in QUIET ? QUIET[state.kind as keyof typeof QUIET] : 'Not saved'}</span>
}

/** What stands in the way of saving. */
export function SaveBanner({ state, onSave, onSettle, ref }: Readonly<Props>) {
  switch (state.kind) {
    case 'saved':
    case 'saving':
    case 'unsaved':
      return null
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
        <Banner ref={ref} tone={WARNING} isAlert>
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
        <Banner ref={ref} tone="border-danger/40 bg-danger/10 text-danger" isAlert>
          {state.message}
        </Banner>
      )
  }
}

function Banner({ ref, tone, isAlert = false, children }: Readonly<{ ref?: Ref<HTMLDivElement>; tone: string; isAlert?: boolean; children: ReactNode }>) {
  return (
    <div ref={ref} tabIndex={ref ? -1 : undefined} role={isAlert ? 'alert' : 'status'} className={`flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border px-4 py-2.5 text-sm ${tone}`}>
      {children}
    </div>
  )
}

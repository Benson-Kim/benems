import { createContext, useMemo, useState } from 'react'

/** What the forms inside a panel tell the panel around them. */
export interface PanelActivity {
  /** Counts a save as running until the server answers. */
  track: <T>(work: Promise<T>) => Promise<T>
  /** A save that failed because the record moved on: the form that sent it may not outlive the reload. */
  notify: (message: string | null) => void
}

export const PanelActivityContext = createContext<PanelActivity>({ track: (work) => work, notify: () => undefined })

export function usePanelActivity() {
  const [running, setRunning] = useState(0)
  const [notice, setNotice] = useState<string | null>(null)
  const activity = useMemo<PanelActivity>(
    () => ({
      track: async (work) => {
        setRunning((count) => count + 1)
        try {
          return await work
        } finally {
          setRunning((count) => count - 1)
        }
      },
      notify: setNotice,
    }),
    [],
  )
  return { activity, isSaving: running > 0, notice }
}

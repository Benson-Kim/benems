import { createContext, useContext, useEffect, useMemo, useState } from 'react'

/** What the forms inside a panel tell the panel around them. */
export interface PanelActivity {
  /** Counts a save as running until the server answers. */
  track: <T>(work: Promise<T>) => Promise<T>
  /** A save that failed because the record moved on: the form that sent it may not outlive the reload. */
  notify: (message: string | null) => void
  /** Whether something written here would be lost by closing the panel. */
  setUnsaved: (isUnsaved: boolean) => void
}

export const PanelActivityContext = createContext<PanelActivity>({ track: (work) => work, notify: () => undefined, setUnsaved: () => undefined })

export function usePanelActivity() {
  const [running, setRunning] = useState(0)
  const [notice, setNotice] = useState<string | null>(null)
  const [isUnsaved, setUnsaved] = useState(false)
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
      setUnsaved,
    }),
    [],
  )
  return { activity, isSaving: running > 0, isUnsaved, notice }
}

/** Tells the panel that the form around it holds changes nobody has saved, and has the browser ask before the tab closes or reloads. */
export function useUnsaved(isUnsaved: boolean) {
  const { setUnsaved } = useContext(PanelActivityContext)
  useEffect(() => {
    setUnsaved(isUnsaved)
    return () => setUnsaved(false)
  }, [isUnsaved, setUnsaved])
  useEffect(() => {
    if (!isUnsaved) return
    const closing = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', closing)
    return () => window.removeEventListener('beforeunload', closing)
  }, [isUnsaved])
}

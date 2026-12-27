import { useRef, useState } from 'react'
import { failureOf } from '@/lib/records/failures'
import { surveysApi } from '../api/surveysApi'
import type { Definition, Problem } from '../api/types'
import { SURVEY_WORDS } from '../model/errors'

/** Asks the server whether a definition could be published. The answer counts only for the definition it was given for. */
export function useDefinitionCheck(current: Definition) {
  const [found, setFound] = useState<{ of: Definition; problems: Problem[]; error: string | null } | null>(null)
  const [busy, setBusy] = useState(false)
  const running = useRef<AbortController | null>(null)

  /** True when nothing is wrong. */
  const check = async (): Promise<boolean> => {
    running.current?.abort()
    const control = new AbortController()
    running.current = control
    setBusy(true)
    try {
      const { problems } = await surveysApi.checkDefinition(current, control.signal)
      if (control.signal.aborted) return false
      setFound({ of: current, problems, error: null })
      return problems.length === 0
    } catch (err) {
      if (!control.signal.aborted) setFound({ of: current, problems: [], error: failureOf(err, 'The survey could not be checked. Try again.', SURVEY_WORDS).message })
      return false
    } finally {
      if (running.current === control) {
        running.current = null
        setBusy(false)
      }
    }
  }

  return { check, busy, result: found?.of === current ? found : null }
}

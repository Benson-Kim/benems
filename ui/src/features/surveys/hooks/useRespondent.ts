import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { errorText } from '@/lib/errors'
import { surveysApi } from '../api/surveysApi'
import type { Answer, Answers, OwnSurvey } from '../api/types'
import { readAnswers } from '../model/answers'
import { Autosave, type SaveState } from './autosave'
import { useServerDay } from './useServerDay'
import { useSurveysKeys } from './useSurveysKeys'

/**
 * One person answering one survey. What they type lives in this component's memory and on the server, never in the
 * browser's storage.
 */
export function useRespondent(survey: OwnSurvey) {
  const client = useQueryClient()
  const keys = useSurveysKeys()
  const [typed, setTyped] = useState<Answers>(survey.answers)
  /** The answers this moment. A file can finish uploading long after the page it was chosen on was drawn. */
  const latest = useRef<Answers>(survey.answers)
  const [saving, setSaving] = useState<SaveState>({ kind: 'saved' })
  const [sending, setSending] = useState<{ busy: boolean; error: string | null }>({ busy: false, error: null })
  /** Files on their way into an answer. Until they are in it, sending or leaving their question would drop them. */
  const [filesOnTheWay, setFilesOnTheWay] = useState(0)
  const isAddingFile = filesOnTheWay > 0
  const isSending = useRef(false)
  const [autosave] = useState(
    () => new Autosave(survey, { save: (answers, version) => surveysApi.saveOwnAnswers(survey.id, answers, version), load: () => surveysApi.getOwnSurvey(survey.id) }, setSaving),
  )
  const today = useServerDay(survey.today)
  const reading = useMemo(() => readAnswers(survey.definition, typed, today), [survey, typed, today])

  useEffect(() => {
    autosave.enter()
    const back = () => autosave.reconnected()
    window.addEventListener('online', back)
    return () => {
      window.removeEventListener('online', back)
      autosave.leave()
    }
  }, [autosave])

  useEffect(() => {
    const leaving = (event: BeforeUnloadEvent) => {
      if (autosave.isDirty || isAddingFile) event.preventDefault()
    }
    window.addEventListener('beforeunload', leaving)
    return () => window.removeEventListener('beforeunload', leaving)
  }, [autosave, isAddingFile])

  const show = (answers: Answers) => {
    latest.current = answers
    setTyped(answers)
  }

  const change = (id: string, update: (current: Answer | undefined) => Answer) => {
    if (isSending.current) return
    show({ ...latest.current, [id]: update(latest.current[id]) })
    autosave.edit(latest.current)
    setSending({ busy: false, error: null })
  }

  /** Counts a file that is being added. Gives back what to call when that is over. */
  const expectFile = useCallback(() => {
    setFilesOnTheWay((count) => count + 1)
    return () => setFilesOnTheWay((count) => count - 1)
  }, [])

  const send = async (): Promise<boolean> => {
    if (isSending.current || isAddingFile) return false
    if (Object.keys(reading.problems).length) return false
    isSending.current = true
    setSending({ busy: true, error: null })
    try {
      const sent = await autosave.submit((version) => surveysApi.sendOwnAnswers(survey.id, reading.answers, version))
      client.setQueryData(keys.ownSurvey(survey.id), sent)
      void client.invalidateQueries({ queryKey: keys.ownList })
      setSending({ busy: false, error: null })
      return true
    } catch (err) {
      setSending({ busy: false, error: errorText(err, 'Your answers could not be sent. Check the messages on this page, then try again.') })
      return false
    } finally {
      isSending.current = false
    }
  }

  return {
    typed,
    reading,
    saving,
    sending,
    isAddingFile,
    expectFile,
    change,
    send,
    clearError: () => setSending((current) => ({ ...current, error: null })),
    saveNow: () => void autosave.flush(),
    settle: (keep: 'mine' | 'theirs') => show(autosave.settle(keep)),
  }
}

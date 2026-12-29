import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { UserFacingError, errorText } from '@/lib/errors'
import { validateUpload } from '@/lib/fileValidation'
import { useKeyedIdempotency } from '@/lib/idempotency'
import { checkedFile, DOCUMENT_KINDS, MAX_DOCUMENT_BYTES, sendFile, type FileStep } from '@/lib/records/files'
import { surveysApi } from '../api/surveysApi'
import { useSurveysKeys } from './useSurveysKeys'

/** Adds one file to an answer: sends it, waits for the server's checks, then gives its id. */
export function useFileAnswer(surveyId: string, onAdded: (id: string) => void) {
  const client = useQueryClient()
  const keys = useSurveysKeys()
  const { keyFor, done } = useKeyedIdempotency()
  const [step, setStep] = useState<FileStep | null>(null)
  const [error, setError] = useState<string | null>(null)
  const running = useRef<AbortController | null>(null)
  useEffect(() => () => running.current?.abort(), [])

  const add = async (chosen: File) => {
    if (running.current) return
    const control = new AbortController()
    running.current = control
    const { signal } = control
    // Once stopped, nothing of this file may show again
    const show = (now: FileStep | null) => {
      if (!signal.aborted) setStep(now)
    }
    setError(null)
    show('sending')
    try {
      if (chosen.size > MAX_DOCUMENT_BYTES) throw new UserFacingError('This file is over 20 MB. Choose a smaller one.')
      const checked = await validateUpload(chosen, DOCUMENT_KINDS)
      if (!checked.ok) throw new UserFacingError(checked.reason)
      const intent = JSON.stringify([surveyId, chosen.name, chosen.size, chosen.lastModified])
      const id = await sendFile(
        { add: () => surveysApi.addFile(surveyId, checked.file.name, { key: keyFor(intent) }), send: surveysApi.sendFile },
        { file: checked.file, signal, onStep: show, onKept: () => done(intent) },
      )
      show('checking')
      await checkedFile(surveysApi.getFile, id, signal)
      await client.invalidateQueries({ queryKey: keys.ownFiles(surveyId) })
      if (!signal.aborted) onAdded(id)
    } catch (err) {
      if (!signal.aborted) setError(errorText(err, 'The file could not be added. Try again.'))
    } finally {
      if (running.current === control) running.current = null
      show(null)
    }
  }

  const stop = () => {
    running.current?.abort()
    running.current = null
    setStep(null)
  }

  return { add, stop, step, error }
}

/** Saves a copy of a file sent with an answer, one at a time. */
export function useOpenFile() {
  const [opening, setOpening] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const open = async (id: string) => {
    if (opening) return
    setOpening(id)
    setError(null)
    try {
      await surveysApi.openFile(id)
    } catch (err) {
      setError(errorText(err, 'The file could not be opened. Try again.'))
    } finally {
      setOpening(null)
    }
  }
  return { open, opening, error }
}

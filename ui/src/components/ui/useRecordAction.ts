import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useQueryClient, type QueryKey } from '@tanstack/react-query'
import { ConflictError } from '@/lib/mockStore'
import { errorText } from '@/lib/errors'
import { invalidateEach } from '@/lib/invalidateEach'
import { showUndoToast } from './undoToastStore'

export type Notice = { tone: 'status' | 'alert'; text: string }

/** `affected` names the queries an action can make out of date; without it, every query is reloaded. */
export function useRecordAction(conflictText: string, initialNotice: Notice | null = null, affected?: readonly QueryKey[]) {
  const queryClient = useQueryClient()
  const normalizedInitial = initialNotice && initialNotice.text.trim() ? initialNotice : null
  const [notice, setNotice] = useState<Notice | null>(normalizedInitial)
  const [busy, setBusy] = useState(false)
  const mountedRef = useRef(true)
  const busyRef = useRef(false)
  const inFlightRef = useRef<Promise<unknown> | null>(null)
  const queuedUndosRef = useRef(0)
  const conflictTextRef = useRef(conflictText)
  const affectedRef = useRef(affected)

  useLayoutEffect(() => {
    conflictTextRef.current = conflictText
    affectedRef.current = affected
  }, [conflictText, affected])

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  const initialNoticeKey = normalizedInitial ? `${normalizedInitial.tone}:${normalizedInitial.text}` : ''
  const [prevInitialNoticeKey, setPrevInitialNoticeKey] = useState(initialNoticeKey)
  if (initialNoticeKey !== prevInitialNoticeKey) {
    setPrevInitialNoticeKey(initialNoticeKey)
    if (normalizedInitial) setNotice(normalizedInitial)
  }

  // With undo, success shows the undo toast instead of the inline line: its Undo runs undo.run
  // with what run returned (the record's new version) and reports undo.done (or any error) even
  // if the user navigated away from the originating page before clicking Undo.
  const act = useCallback(
    <T>(run: () => Promise<T>, done: string, undo?: { run: (result: T) => Promise<unknown>; done: string }) => {
      const execute = async <R>(
        fn: () => Promise<R>,
        doneText: string,
        nextUndo: { run: (result: R) => Promise<unknown>; done: string } | undefined,
        waitForInFlight: boolean,
      ): Promise<boolean> => {
        if (waitForInFlight) {
          queuedUndosRef.current += 1
          try {
            while (inFlightRef.current) {
              await inFlightRef.current.catch(() => undefined)
            }
          } finally {
            queuedUndosRef.current -= 1
          }
        } else if (busyRef.current || queuedUndosRef.current > 0) {
          return false
        }

        busyRef.current = true
        if (mountedRef.current) setBusy(true)

        let settled = false
        let task: Promise<boolean> | null = null
        task = (async () => {
          try {
            const result = await fn()
            if (nextUndo) {
              if (mountedRef.current) setNotice(null)
              let undone = false
              showUndoToast(doneText, () => {
                if (undone) return
                undone = true
                void execute(() => nextUndo.run(result), nextUndo.done, undefined, true)
              })
            } else if (mountedRef.current) {
              setNotice(doneText.trim() ? { tone: 'status', text: doneText } : null)
            } else {
              showUndoToast(doneText)
            }
            return true
          } catch (err) {
            const message =
              err instanceof ConflictError
                ? conflictTextRef.current.trim() || 'This record changed. Try again.'
                : errorText(err, 'That did not work. Try again.')
            if (mountedRef.current) setNotice({ tone: 'alert', text: message })
            else showUndoToast(message)
            return false
          } finally {
            if (affectedRef.current) await invalidateEach(queryClient, affectedRef.current)
            else await queryClient.invalidateQueries().catch(() => undefined)
            settled = true
            busyRef.current = false
            if (inFlightRef.current === task) inFlightRef.current = null
            if (mountedRef.current && queuedUndosRef.current === 0) setBusy(false)
          }
        })()

        if (!settled) inFlightRef.current = task
        return task
      }

      return execute(run, done, undo, false)
    },
    [queryClient],
  )

  return { notice, setNotice, act, busy }
}

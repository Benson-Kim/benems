import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { ConflictError } from '@/lib/mockStore'
import { UserFacingError } from '@/lib/errors'
import { showUndoToast } from './undoToastStore'

export type Notice = { tone: 'status' | 'alert'; text: string }

export function useRecordAction(conflictText: string, initialNotice: Notice | null = null) {
  const queryClient = useQueryClient()
  const [notice, setNotice] = useState<Notice | null>(initialNotice)

  // With undo, success shows the undo toast instead of the inline line: its Undo runs undo.run
  // with what run returned (the record's new version) and reports undo.done in the usual way.
  const act = async <T>(run: () => Promise<T>, done: string, undo?: { run: (result: T) => Promise<unknown>; done: string }) => {
    try {
      const result = await run()
      if (undo) {
        setNotice(null)
        showUndoToast(done, () => void act(() => undo.run(result), undo.done))
      } else setNotice({ tone: 'status', text: done })
      return true
    } catch (err) {
      setNotice({
        tone: 'alert',
        text:
          err instanceof ConflictError
            ? conflictText
            : err instanceof UserFacingError
              ? err.message
              : 'That did not work. Try again.',
      })
      return false
    } finally {
      void queryClient.invalidateQueries()
    }
  }

  return { notice, setNotice, act }
}

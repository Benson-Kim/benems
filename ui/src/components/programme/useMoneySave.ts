import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useStaleSave } from '@/components/ui/useStaleSave'
import { UserFacingError } from '@/lib/errors'
import type { StoredRecord } from '@/lib/mockStore'

export function useMoneySave<R extends StoredRecord, I>(
  queryKey: readonly unknown[],
  record: R | undefined,
  run: (input: I, base?: R) => Promise<R>,
  onSaved: (saved: R) => void,
) {
  const queryClient = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const conflict = useStaleSave(record)
  const save = useMutation({
    mutationFn: ({ input, base }: { input: I; base?: R }) => run(input, base),
    onSuccess: (saved) => {
      void queryClient.invalidateQueries({ queryKey })
      onSaved(saved)
    },
    onError: (err) => {
      if (conflict.caught(err)) return
      setError(err instanceof UserFacingError ? err.message : 'This could not be saved. Try again.')
    },
  })
  return { error, setError, conflict, save }
}

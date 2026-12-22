import { useEffect, useRef, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useStaleSave } from '@/components/ui/useStaleSave'
import { UserFacingError } from '@/lib/errors'
import { ConflictError, type StoredRecord } from '@/lib/mockStore'

export function useMoneySave<R extends StoredRecord, I>(
  queryKey: readonly unknown[],
  record: R | undefined,
  run: (input: I, base?: R) => Promise<R>,
  onSaved: (saved: R) => void,
) {
  const queryClient = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const conflict = useStaleSave(record)
  const inFlightRef = useRef(false)
  const onSavedRef = useRef(onSaved)
  useEffect(() => {
    onSavedRef.current = onSaved
  }, [onSaved])

  const mutation = useMutation({
    mutationFn: ({ input, base }: { input: I; base?: R }) => run(input, base),
    onMutate: () => queryKey,
    onSuccess: async (_saved, _variables, targetQueryKey) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: targetQueryKey ?? queryKey }),
        queryClient.invalidateQueries({ queryKey: ['event-footprint'] }),
      ])
    },
    onError: (err, _variables, targetQueryKey) => {
      if (err instanceof ConflictError) {
        void queryClient.invalidateQueries({ queryKey: targetQueryKey ?? queryKey })
        void queryClient.invalidateQueries({ queryKey: ['event-footprint'] })
      }
    },
    onSettled: () => {
      inFlightRef.current = false
    },
  })

  const mutate = (variables: { input: I; base?: R }) => {
    if (inFlightRef.current) return
    inFlightRef.current = true
    setError(null)
    mutation.mutate(variables, {
      onSuccess: (saved) => {
        onSavedRef.current(saved)
      },
      onError: (err) => {
        if (conflict.caught(err, variables.base?.id)) return
        setError(err instanceof UserFacingError && err.message.trim() ? err.message : 'This could not be saved. Try again.')
      },
    })
  }

  return { error, setError, conflict, save: { isPending: mutation.isPending, isInFlight: () => inFlightRef.current || mutation.isPending, mutate } }
}

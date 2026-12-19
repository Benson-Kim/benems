import { useState } from 'react'
import { ConflictError, type StoredRecord } from '@/lib/mockStore'

export interface Stale<T> {
  current: T | null
}

export function useStaleSave<T extends StoredRecord>(record: T | undefined) {
  const [base, setBase] = useState(record)
  const [stale, setStale] = useState<Stale<T> | null>(null)
  const settle = (current: T) => {
    setBase(current)
    setStale(null)
  }

  return {
    base,
    stale,
    advance: (from: T, saved: T) => {
      if (base?.id === from.id && base.version === from.version) setBase(saved)
    },
    caught: (err: unknown) => {
      if (!(err instanceof ConflictError)) return false
      setStale({ current: err.current as T | null })
      return true
    },
    loadLatest: (apply: (current: T) => void) => {
      if (!stale?.current) return
      apply(stale.current)
      settle(stale.current)
    },
    overwrite: (save: (current: T) => void) => {
      if (!stale?.current) return
      save(stale.current)
      settle(stale.current)
    },
  }
}

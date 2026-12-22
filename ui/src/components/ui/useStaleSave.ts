import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { ConflictError, type StoredRecord } from '@/lib/mockStore'

export interface Stale<T> {
  current: T | null
}

export function useStaleSave<T extends StoredRecord>(record: T | undefined) {
  const [base, setBase] = useState(record)
  const [stale, setStale] = useState<Stale<T> | null>(null)
  const mountedRef = useRef(true)
  const staleRef = useRef<Stale<T> | null>(null)
  const baseRef = useRef<T | undefined>(record)

  const recordId = record?.id
  const [prevRecordId, setPrevRecordId] = useState(recordId)
  if (recordId !== prevRecordId) {
    setPrevRecordId(recordId)
    setBase(record)
    setStale(null)
  }

  useLayoutEffect(() => {
    staleRef.current = stale
  }, [stale])

  useLayoutEffect(() => {
    baseRef.current = base
  }, [base])

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  const settle = useCallback((current: T) => {
    staleRef.current = null
    baseRef.current = current
    if (!mountedRef.current) return
    setBase(current)
    setStale(null)
  }, [])

  const advance = useCallback((from: T, saved: T) => {
    if (baseRef.current?.id === from.id && baseRef.current.version === from.version) {
      baseRef.current = saved
    }
    if (!mountedRef.current) return
    setBase((current) => (current?.id === from.id && current.version === from.version ? saved : current))
  }, [])

  const caught = useCallback((err: unknown, expectedId?: string) => {
    if (!(err instanceof ConflictError)) return false
    const current = err.current as T | null
    const activeId = baseRef.current?.id
    if (expectedId !== undefined && expectedId !== activeId) return true
    if (current && current.id !== activeId) return true
    const next: Stale<T> = { current }
    staleRef.current = next
    if (mountedRef.current) setStale(next)
    return true
  }, [])

  const loadLatest = useCallback(
    (apply: (current: T) => void) => {
      const target = staleRef.current?.current
      if (!target || target.archivedAt) return
      settle(target)
      apply(target)
    },
    [settle],
  )

  const overwrite = useCallback(
    (save: (current: T) => boolean | void) => {
      const target = staleRef.current?.current
      if (!target || target.archivedAt) return
      const prevStale = staleRef.current
      const prevBase = baseRef.current
      const rollback = () => {
        staleRef.current = prevStale
        baseRef.current = prevBase
        if (mountedRef.current) {
          setBase(prevBase)
          setStale(prevStale)
        }
      }
      settle(target)
      try {
        if (save(target) === false) rollback()
      } catch (err) {
        rollback()
        throw err
      }
    },
    [settle],
  )

  return {
    base,
    stale,
    advance,
    caught,
    loadLatest,
    overwrite,
  }
}

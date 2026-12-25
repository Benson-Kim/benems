import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import type { LinkFilters } from '@/lib/records/linkFilters'

const TYPING_PAUSE_MS = 300

/** The value once it has stopped changing, so typing a name sends one search and not one per letter. */
export function useSettled(value: string): string {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), TYPING_PAUSE_MS)
    return () => clearTimeout(timer)
  }, [value])
  return settled
}

/** The filters in the page's link, which is their only copy. */
export function useLinkFilters<T extends object>(link: LinkFilters<T>) {
  const [params, setParams] = useSearchParams()
  return {
    filters: useMemo(() => link.read(params), [link, params]),
    setFilters: (change: Partial<T>) => setParams((current) => link.write(current, change), { replace: true }),
  }
}

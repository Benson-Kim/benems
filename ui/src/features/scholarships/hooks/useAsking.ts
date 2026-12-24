import { useState } from 'react'

/** Whether a confirmation is open. It lapses when the record changes, because it described the record as it was. */
export function useAsking(version: number) {
  const [askedAt, setAskedAt] = useState<number | null>(null)
  return { isAsking: askedAt === version, ask: () => setAskedAt(version), stopAsking: () => setAskedAt(null) }
}

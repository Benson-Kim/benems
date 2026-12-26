import { useEffect, useState } from 'react'
import { orgTodayIso } from '@/lib/dates'
import { serverDay } from '../model/answers'

const LOOK_EVERY_MS = 60_000

/** The server's date, moved on when midnight passes while the page stays open, with or without a connection. */
export function useServerDay(today: string): string {
  const [loaded] = useState(() => ({ server: today, device: orgTodayIso() }))
  const [device, setDevice] = useState(loaded.device)
  useEffect(() => {
    const timer = setInterval(() => setDevice(orgTodayIso()), LOOK_EVERY_MS)
    return () => clearInterval(timer)
  }, [])
  return serverDay(loaded.server, loaded.device, device)
}

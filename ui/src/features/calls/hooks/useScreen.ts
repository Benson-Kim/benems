import { useEffect, useState } from 'react'

/** The camera's picture for the person in front of it. Nothing of it is sent. */
export function useCameraPreview(isOn: boolean): { stream: MediaStream | null; problem: string | null } {
  const [shown, setShown] = useState<{ stream: MediaStream | null; problem: string | null }>({ stream: null, problem: null })
  useEffect(() => {
    if (!isOn) return undefined
    let isOver = false
    let opened: MediaStream | null = null
    const close = () => opened?.getTracks().forEach((track) => track.stop())
    const open = async () => {
      try {
        opened = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 360 } })
        if (isOver) close()
        else setShown({ stream: opened, problem: null })
      } catch {
        if (!isOver) setShown({ stream: null, problem: 'Your camera could not be opened. Allow it in the browser’s settings for this site, or join without it.' })
      }
    }
    void open()
    return () => {
      isOver = true
      close()
      setShown({ stream: null, problem: null })
    }
  }, [isOn])
  return shown
}

const secondsTo = (until: string | null) => (until === null ? null : Math.max(0, Math.ceil((Date.parse(until) - Date.now()) / 1000)))

/** Whole seconds left until then. */
export function useSecondsLeft(until: string | null): number | null {
  const [, setTicks] = useState(0)
  const left = secondsTo(until)
  useEffect(() => {
    if (until === null) return undefined
    const timer = setInterval(() => setTicks((ticks) => ticks + 1), 500)
    return () => clearInterval(timer)
  }, [until])
  return left
}

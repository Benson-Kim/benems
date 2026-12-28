const BASE = import.meta.env.BASE_URL.endsWith('/') ? import.meta.env.BASE_URL : `${import.meta.env.BASE_URL}/`

export const callAddress = (callId: string) => `${BASE}calls/${encodeURIComponent(callId)}`
export const roomAddress = (roomId: string) => `${BASE}chat/${encodeURIComponent(roomId)}`

const isCallPath = (path: string) => path.startsWith(`${BASE}calls/`)

/** Elsewhere a page must not keep the rights of a call, and only loading it anew takes them away. */
export const isAtCall = () => isCallPath(window.location.pathname)

/**
 * Whether the page was opened from the server at a call's address. Only then did the server let it use the microphone,
 * camera and screen; moving there inside the app leaves the page with the rights it was opened with.
 */
export function wasOpenedAsCall(): boolean {
  const [opened] = performance.getEntriesByType('navigation')
  return !opened?.name || isCallPath(new URL(opened.name).pathname)
}

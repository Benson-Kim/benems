const BASE = import.meta.env.BASE_URL.endsWith('/') ? import.meta.env.BASE_URL : `${import.meta.env.BASE_URL}/`

export const callAddress = (callId: string) => `${BASE}calls/${encodeURIComponent(callId)}`
export const roomAddress = (roomId: string) => `${BASE}chat/${encodeURIComponent(roomId)}`

/**
 * Whether the page was opened from the server at a call's address. Only then did the server let it use the microphone,
 * camera and screen; moving there inside the app leaves the page with the rights it was opened with.
 */
export function wasOpenedAsCall(): boolean {
  const [opened] = performance.getEntriesByType('navigation')
  return !opened?.name || new URL(opened.name).pathname.startsWith(`${BASE}calls/`)
}

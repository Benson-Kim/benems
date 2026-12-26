import type { Envelope } from './types'

const PROTOCOL = 'benems.chat.v1'
const ACCESS_ENDED = 4401
const LONGEST_WAIT_MS = 60_000

type Frame =
  | { type: 'ping' }
  | { type: 'envelopes'; room_id: string; items: Envelope[] }
  | { type: 'room'; room_id: string }
  | { type: 'gone'; room_id: string }

export interface LiveHandlers {
  onEnvelopes(roomId: string, items: Envelope[]): void
  /** Something about a room that is not being followed changed. */
  onRoom(roomId: string): void
  onGone(roomId: string): void
  /** False while messages have to be asked for instead. */
  onLive(isLive: boolean): void
  /** The server closed the connection because the access behind it ended. */
  onAccessEnded(): void
}

export interface Live {
  follow(roomId: string, afterSeq: number): void
  unfollow(roomId: string): void
  end(): void
}

const socketAddress = (deviceId: string) => {
  const address = new URL('/ws/v1/chat', window.location.href)
  address.protocol = address.protocol === 'https:' ? 'wss:' : 'ws:'
  address.searchParams.set('device_id', deviceId)
  return address.href
}

/** Tells of new messages as they arrive, and opens the connection again whenever it drops. */
export function openLive({ deviceId, grantId, handlers }: { deviceId: string; grantId: string; handlers: LiveHandlers }): Live {
  const followed = new Map<string, number>()
  let socket: WebSocket | null = null
  let timer: ReturnType<typeof setTimeout> | undefined
  let failures = 0
  let isOver = false

  const say = (frame: object) => {
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(frame))
  }

  function take(frame: Frame) {
    if (frame.type === 'ping') say({ type: 'pong' })
    else if (frame.type === 'room') handlers.onRoom(frame.room_id)
    else if (frame.type === 'gone') {
      followed.delete(frame.room_id)
      handlers.onGone(frame.room_id)
    } else {
      const newest = frame.items.at(-1)?.seq
      if (newest !== undefined && followed.has(frame.room_id)) followed.set(frame.room_id, newest)
      handlers.onEnvelopes(frame.room_id, frame.items)
    }
  }

  function connect() {
    // The grant goes in the handshake because a browser cannot set headers on it
    const opened = new WebSocket(socketAddress(deviceId), [PROTOCOL, `grant.${grantId}`])
    socket = opened
    opened.onopen = () => {
      failures = 0
      for (const [room_id, after_seq] of followed) say({ type: 'follow', room_id, after_seq })
      handlers.onLive(true)
    }
    opened.onmessage = ({ data }) => take(JSON.parse(String(data)) as Frame)
    opened.onclose = ({ code }) => {
      if (isOver) return
      handlers.onLive(false)
      if (code === ACCESS_ENDED) handlers.onAccessEnded()
      failures += 1
      const wait = Math.min(LONGEST_WAIT_MS, 1000 * 2 ** failures)
      // Spread out, so that a restart of the server does not bring everyone back at once
      timer = setTimeout(connect, wait * (0.5 + Math.random() / 2))
    }
  }

  connect()
  return {
    follow: (roomId, afterSeq) => {
      followed.set(roomId, afterSeq)
      say({ type: 'follow', room_id: roomId, after_seq: afterSeq })
    },
    unfollow: (roomId) => {
      followed.delete(roomId)
      say({ type: 'unfollow', room_id: roomId })
    },
    end: () => {
      isOver = true
      clearTimeout(timer)
      socket?.close(1000)
    },
  }
}

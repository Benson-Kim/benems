import { UserFacingError } from '@/lib/errors'
import { trustedScriptUrl } from '@/lib/trustedTypes'
import { BIND_CALL_MEDIA_PORT, type Answered, type Asked, type ReplyMessage, type RequestMessage, type RequestName } from './model/workerProtocol'
import workerUrl from './workers/chatCrypto.worker.ts?worker&url'

export interface ChatBridge {
  ask<N extends RequestName>(name: N, input: Asked<N>, transfer?: Transferable[]): Promise<Answered<N>>
  /** Joins the worker to the one that encrypts calls. Keys cross this port, so its other end belongs in that worker and nowhere else. */
  bindCallMediaPort(port: MessagePort): void
  end(): void
}

interface Waiting {
  resolve: (output: never) => void
  reject: (error: Error) => void
}

const ENDED = 'Conversations were closed in this tab. Open them again.'

/** The only way the page reaches the keys: by asking the worker that holds them. */
export function startBridge(onEnded: () => void): ChatBridge {
  const worker = new Worker(trustedScriptUrl(workerUrl), { type: 'module', name: 'chat' })
  const waiting = new Map<number, Waiting>()
  let last = 0
  let isOver = false

  function end() {
    if (isOver) return
    isOver = true
    worker.terminate()
    for (const { reject } of waiting.values()) reject(new UserFacingError(ENDED, { code: 'chat_ended' }))
    waiting.clear()
  }

  worker.onmessage = ({ data }: MessageEvent<ReplyMessage>) => {
    if (data.id === null) {
      end()
      onEnded()
      return
    }
    const asked = waiting.get(data.id)
    waiting.delete(data.id)
    if (data.ok) asked?.resolve(data.output as never)
    else asked?.reject(new UserFacingError(data.message, { code: data.code }))
  }
  worker.onerror = (event) => {
    event.preventDefault()
    end()
    onEnded()
  }

  return {
    ask: (name, input, transfer = []) =>
      new Promise((resolve, reject) => {
        if (isOver) {
          reject(new UserFacingError(ENDED, { code: 'chat_ended' }))
          return
        }
        last += 1
        waiting.set(last, { resolve, reject })
        const message: RequestMessage = { id: last, name, input }
        worker.postMessage(message, transfer)
      }),
    bindCallMediaPort: (port) => worker.postMessage({ name: BIND_CALL_MEDIA_PORT }, [port]),
    end,
  }
}

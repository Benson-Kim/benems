import { BIND_CALL_MEDIA_PORT, type ReplyMessage, type RequestMessage } from '../model/workerProtocol'
import { searchShelfName, shelfName } from '../model/shelfNames'
import { chatWorker, type Places } from './core/chatWorker'
import { ChatProblem } from './core/problem'
import { openShelf } from './core/shelf'

/** The part of a worker's own global this file uses. The page's types describe a window instead. */
const scope = self as unknown as {
  onmessage: ((event: MessageEvent<RequestMessage | { name: typeof BIND_CALL_MEDIA_PORT }>) => void) | null
  postMessage(message: ReplyMessage, transfer?: Transferable[]): void
  close(): void
}

function ended() {
  scope.postMessage({ id: null, event: 'ended' })
  scope.close()
}

/** A page that is closing lets go of the device a moment after the next one asks for it. */
const PATIENCE_MS = 1500
const held = new Set<string>()

const places: Places = {
  open: async (userId) => ({ main: await openShelf(shelfName(userId)), words: await openShelf(searchShelfName(userId)) }),
  hold: async (userId, takeOver) => {
    const name = shelfName(userId)
    if (held.has(name)) return true
    const options: LockOptions = takeOver ? { steal: true } : { signal: AbortSignal.timeout(PATIENCE_MS) }
    return new Promise((resolve, reject) => {
      const holding = navigator.locks.request(name, options, () => {
        held.add(name)
        resolve(true)
        // Kept until the worker ends or another tab takes it
        return new Promise(() => undefined)
      })
      holding.catch((error: unknown) => {
        if (held.has(name)) ended()
        else if (error instanceof DOMException && error.name === 'TimeoutError') resolve(false)
        else reject(error as Error)
      })
    })
  },
}

const worker = chatWorker(places)

/** Large results are handed over instead of copied. */
function transfers(output: unknown): Transferable[] {
  const file = output as { ciphertext?: unknown; bytes?: unknown } | null
  return [file?.ciphertext, file?.bytes].flatMap((part) => (part instanceof Uint8Array ? [part.buffer as ArrayBuffer] : []))
}

scope.onmessage = (event) => {
  if (event.data.name === BIND_CALL_MEDIA_PORT) {
    worker.bindCallMediaPort(event.ports[0])
    return
  }
  const { id, name, input } = event.data as RequestMessage
  worker.answer(name, input as never).then(
    (output) => scope.postMessage({ id, ok: true, output }, transfers(output)),
    (error: unknown) => {
      const known = error instanceof ChatProblem
      scope.postMessage({ id, ok: false, code: known ? error.code : null, message: known ? error.message : 'Something went wrong on this device. Reload the page and try again.' })
    },
  )
}

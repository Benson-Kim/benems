import { trustedScriptUrl } from '@/lib/trustedTypes'
import type { CryptoStanding, FromMediaWorker, MediaKind, PipeOptions, ToMediaWorker } from './model/mediaProtocol'
import workerUrl from './workers/mediaCrypto.worker.ts?worker&url'

interface EncodedStreams {
  readable: ReadableStream
  writable: WritableStream
}
type WithStreams<T> = T & { createEncodedStreams?: () => EncodedStreams }
type Transformer = new (worker: Worker, options: PipeOptions) => RTCRtpReceiver['transform']

const transformer = () => (globalThis as { RTCRtpScriptTransform?: Transformer }).RTCRtpScriptTransform
const givesStreams = () => typeof RTCRtpSender !== 'undefined' && 'createEncodedStreams' in RTCRtpSender.prototype

/** Whether this browser lets a page encrypt what a call sends. Without that nobody may join an encrypted call with it. */
export const canProtectMedia = () => transformer() !== undefined || givesStreams()

export interface MediaCrypto {
  /** One connection of this device to the call. Resolves once frames of it can be counted. */
  begin(rejoinSeq: number): Promise<void>
  /** Stops everything that would be sent with keys older than this. */
  require(epoch: number): void
  /** Lets nothing through in either direction, whatever the media server allows. */
  silence(isSilent: boolean): void
  protectSender(sender: RTCRtpSender, media: MediaKind): void
  protectReceiver(receiver: RTCRtpReceiver, media: MediaKind, identity: string): void
  end(): void
}

interface Handlers {
  onStanding(standing: CryptoStanding): void
  /** The worker is gone. Nothing more is sent, because frames only leave through it. */
  onStopped(): void
}

/**
 * Starts the worker that encrypts one call. `givePort` takes the end of the channel that belongs to the worker which
 * holds the conversation's keys, so the page passes on a port and never a key.
 */
export function startMediaCrypto(callId: string, givePort: (port: MessagePort) => void, handlers: Handlers): MediaCrypto {
  const worker = new Worker(trustedScriptUrl(workerUrl), { type: 'module', name: 'call' })
  const pipes = new WeakMap<RTCRtpSender | RTCRtpReceiver, number>()
  let waiting: { rejoinSeq: number; resolve: () => void; reject: (error: Error) => void } | null = null
  let last = 0
  let isOver = false

  const tell = (message: ToMediaWorker, transfer: Transferable[] = []) => worker.postMessage(message, transfer)

  function end() {
    if (isOver) return
    isOver = true
    worker.terminate()
    waiting?.reject(new Error('The call was closed.'))
    waiting = null
  }

  const stopped = () => {
    if (isOver) return
    end()
    handlers.onStopped()
  }

  worker.onmessage = ({ data }: MessageEvent<FromMediaWorker>) => {
    if (data.kind === 'standing') handlers.onStanding(data)
    else if (data.kind === 'failed') stopped()
    else if (waiting?.rejoinSeq === data.rejoin_seq) {
      waiting.resolve()
      waiting = null
    }
  }
  worker.onerror = (event) => {
    event.preventDefault()
    stopped()
  }

  const { port1, port2 } = new MessageChannel()
  tell({ kind: 'open', call_session_id: callId }, [port2])
  givePort(port1)

  /** A sender or receiver can be used for one track after another, and its frames can be led away only once. */
  function lead(leg: WithStreams<RTCRtpSender> | WithStreams<RTCRtpReceiver>, direction: PipeOptions['direction'], media: MediaKind): number {
    const known = pipes.get(leg)
    if (known !== undefined) return known
    last += 1
    const pipe: PipeOptions = { id: last, direction, media }
    // Where both exist, the connection is opened so that no frame passes before its streams were asked for
    if (leg.createEncodedStreams) {
      const { readable, writable } = leg.createEncodedStreams()
      tell({ kind: 'pipe', pipe, readable, writable }, [readable, writable] as unknown as Transferable[])
    } else {
      const Transform = transformer()
      if (!Transform) throw new Error('This browser cannot encrypt calls.')
      leg.transform = new Transform(worker, pipe)
    }
    pipes.set(leg, pipe.id)
    return pipe.id
  }

  return {
    begin: (rejoinSeq) =>
      new Promise((resolve, reject) => {
        waiting?.reject(new Error('Another connection was begun.'))
        waiting = null
        if (isOver) {
          reject(new Error('The call was closed.'))
          return
        }
        waiting = { rejoinSeq, resolve, reject }
        tell({ kind: 'begin', rejoin_seq: rejoinSeq })
      }),
    require: (epoch) => tell({ kind: 'require', epoch }),
    silence: (isSilent) => tell({ kind: 'silence', is_silent: isSilent }),
    protectSender: (sender, media) => void lead(sender, 'send', media),
    protectReceiver: (receiver, media, identity) => tell({ kind: 'point', id: lead(receiver, 'receive', media), identity }),
    end,
  }
}

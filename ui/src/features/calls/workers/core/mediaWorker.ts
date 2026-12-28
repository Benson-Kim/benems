import type { CallKeyMessage } from '@/features/chat'
import type { FromMediaWorker, PipeOptions, ToMediaWorker } from '../../model/mediaProtocol'
import type { VideoFrameType } from './frames'
import { frameCounter } from './frameCounter'
import { incoming, outgoing, type MediaFrame } from './frameGate'
import { keyRing } from './keyRing'
import type { Bytes } from './sframe'

/** The part of an encoded frame that is used here, whichever way the browser hands it over. */
export interface EncodedFrame {
  data: ArrayBuffer
  type?: VideoFrameType
}

export interface MediaWorkerTools {
  nextBoot: (callId: string) => Promise<number>
  post: (message: FromMediaWorker) => void
  now?: () => number
}

/** Seals what this device sends in a call and opens what the others send. */
export function mediaWorker({ nextBoot, post, now }: MediaWorkerTools) {
  const ring = keyRing(now)
  const receive = incoming(ring)
  const speakers = new Map<number, string>()
  let callId: string | null = null
  let rejoinSeq: number | null = null
  let isSilent = false
  let send: ((frame: MediaFrame) => Promise<Bytes | null>) | null = null

  const report = () =>
    post({ kind: 'standing', epoch: ring.epoch(), is_held: ring.isHeld() || rejoinSeq === null || !ring.hasKeyFor(rejoinSeq), sas: ring.sas(), device_count: ring.deviceCount() })

  async function begin(next: number): Promise<void> {
    if (callId === null) throw new Error('No call is open.')
    // Whatever is still being captured belongs to the connection before, whose count must not go on
    send = null
    rejoinSeq = next
    const id = callId
    const counter = await frameCounter(() => nextBoot(id))
    if (rejoinSeq !== next) return
    send = outgoing(ring, next, counter)
    post({ kind: 'begun', rejoin_seq: next })
    report()
  }

  async function pass({ id, direction, media }: PipeOptions, frame: EncodedFrame): Promise<Bytes | null> {
    if (isSilent) return null
    const given: MediaFrame = { media, type: frame.type, data: new Uint8Array(frame.data) }
    if (direction === 'send') return send ? send(given) : null
    const identity = speakers.get(id)
    return identity === undefined ? null : receive(identity, given)
  }

  return {
    listen: (port: MessagePort) => {
      port.onmessage = ({ data }: MessageEvent<CallKeyMessage>) => {
        if (data.kind !== 'call_key' || data.call_session_id !== callId) return
        ring.take(data)
        report()
      }
    },

    hear: (message: Exclude<ToMediaWorker, { kind: 'pipe' }>) => {
      if (message.kind === 'open') callId = message.call_session_id
      else if (message.kind === 'point') speakers.set(message.id, message.identity)
      else if (message.kind === 'silence') isSilent = message.is_silent
      else if (message.kind === 'require') {
        ring.require(message.epoch)
        report()
      } else begin(message.rejoin_seq).catch(() => post({ kind: 'failed' }))
    },

    pipe: (options: PipeOptions, readable: ReadableStream<EncodedFrame>, writable: WritableStream<EncodedFrame>) => {
      const gate = new TransformStream<EncodedFrame, EncodedFrame>({
        transform: async (frame, controller) => {
          const passed = await pass(options, frame).catch(() => null)
          // The silence may have begun while this was being sealed or opened
          if (!passed || isSilent) return
          frame.data = passed.buffer
          controller.enqueue(frame)
        },
      })
      // It ends with an error whenever a track goes away
      void readable.pipeThrough(gate).pipeTo(writable).catch(() => undefined)
    },
  }
}

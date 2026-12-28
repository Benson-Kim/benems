import type { CallKeyMessage } from '@/features/chat'
import { identityOf, type CallPlace, type FromMediaWorker, type MediaKind } from '../model/mediaProtocol'
import { mediaWorker, type EncodedFrame } from './core/mediaWorker'

export const CALL = '3f0c2c5e-8d2a-4c55-9a53-0d6f1f2b7a10'

export const place = (leaf_index: number): CallPlace => ({ leaf_index, user_id: `user-${leaf_index}`, device_id: `device-${leaf_index}` })

/** Keys as a group gives them out: the same for everyone who names the same epoch and connection. */
export async function callKey(change: { epoch?: number; own?: number; members?: CallPlace[]; rejoin_seq?: number } = {}): Promise<CallKeyMessage> {
  const { epoch = 1, own = 0, members = [place(0), place(1)], rejoin_seq = 0 } = change
  const raw = new Uint8Array(await crypto.subtle.digest('SHA-256', Uint8Array.of(epoch, rejoin_seq)))
  const key = await crypto.subtle.importKey('raw', raw, 'HKDF', false, ['deriveKey', 'deriveBits'])
  return { kind: 'call_key', room_id: 'room', call_session_id: CALL, rejoin_seq, epoch, own_leaf: own, members, key, sas: Uint8Array.of(0, 1, 0, 2, 0, epoch) }
}

/** The numbers of starts a device has stored, which outlive its worker. */
export function storedBoots() {
  let last = 0
  return () => {
    last += 1
    return Promise.resolve(last)
  }
}

/** One person's worker, with a stream to put frames into and one to read them from. */
export class TestCaller {
  readonly said: FromMediaWorker[] = []
  readonly worker: ReturnType<typeof mediaWorker>
  readonly #keys: MessagePort
  #pipes = 0

  constructor({ nextBoot = storedBoots(), now }: { nextBoot?: () => Promise<number>; now?: () => number } = {}) {
    this.worker = mediaWorker({ nextBoot, post: (message) => this.said.push(message), now })
    const { port1, port2 } = new MessageChannel()
    this.worker.listen(port2)
    this.#keys = port1
    this.worker.hear({ kind: 'open', call_session_id: CALL })
  }

  close = () => this.#keys.close()

  async keys(...messages: CallKeyMessage[]): Promise<void> {
    const before = this.said.length
    for (const message of messages) this.#keys.postMessage(message)
    await until(() => this.said.length >= before + messages.length)
  }

  async begin(rejoin_seq = 0): Promise<void> {
    this.worker.hear({ kind: 'begin', rejoin_seq })
    await until(() => this.said.some((message) => message.kind === 'begun' && message.rejoin_seq === rejoin_seq))
  }

  /** Each call gives back what came out for one frame, or null when nothing did. */
  pipe(direction: 'send' | 'receive', media: MediaKind, from?: number) {
    this.#pipes += 1
    const id = this.#pipes
    const into = new TransformStream<EncodedFrame, EncodedFrame>()
    const out = new TransformStream<EncodedFrame, EncodedFrame>()
    if (from !== undefined) this.worker.hear({ kind: 'point', id, identity: identityOf(place(from)) })
    this.worker.pipe({ id, direction, media }, into.readable, out.writable)
    const writer = into.writable.getWriter()
    const reader = out.readable.getReader()
    let waiting = reader.read()
    return async (data: Uint8Array, type?: EncodedFrame['type']): Promise<Uint8Array | null> => {
      void writer.write({ data: new Uint8Array(data).buffer, type })
      const passed = await Promise.race([waiting, new Promise<null>((resolve) => setTimeout(resolve, 250, null))])
      if (!passed?.value) return null
      waiting = reader.read()
      return new Uint8Array(passed.value.data)
    }
  }
}

export async function until(isTrue: () => boolean): Promise<void> {
  for (let tries = 0; !isTrue(); tries += 1) {
    if (tries > 200) throw new Error('It did not happen.')
    await new Promise((resolve) => setTimeout(resolve, 5))
  }
}

import type { FromMediaWorker, PipeOptions, ToMediaWorker } from '../model/mediaProtocol'
import { nextBoot } from './core/boots'
import { mediaWorker, type EncodedFrame } from './core/mediaWorker'

/** The part of a worker's own global this file uses. The page's types describe a window instead. */
const scope = self as unknown as {
  onmessage: ((event: MessageEvent<ToMediaWorker>) => void) | null
  onrtctransform: ((event: { transformer: { readable: ReadableStream<EncodedFrame>; writable: WritableStream<EncodedFrame>; options: PipeOptions } }) => void) | null
  postMessage(message: FromMediaWorker): void
}

const worker = mediaWorker({ nextBoot, post: (message) => scope.postMessage(message) })

scope.onrtctransform = ({ transformer }) => worker.pipe(transformer.options, transformer.readable, transformer.writable)

scope.onmessage = ({ data, ports }) => {
  if (data.kind === 'pipe') {
    worker.pipe(data.pipe, data.readable, data.writable)
    return
  }
  if (data.kind === 'open') worker.listen(ports[0])
  worker.hear(data)
}

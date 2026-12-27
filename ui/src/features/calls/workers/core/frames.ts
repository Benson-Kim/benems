import type { MediaKind } from '../../model/mediaProtocol'

export type VideoFrameType = 'key' | 'delta' | 'empty'

const OPUS_TOC = 1
const VP8_KEY_FRAME = 10
const VP8_DELTA_FRAME = 3

/**
 * How much of a frame stays readable, because the media server and the browser look at it on the way: the first byte
 * of sound, and of a picture the start that says its size and whether it stands alone. Null for a frame with nothing in it.
 */
export function clearSize(media: MediaKind, type: VideoFrameType | undefined, length: number): number | null {
  if (length === 0 || type === 'empty') return null
  const size = media === 'audio' ? OPUS_TOC : type === 'key' ? VP8_KEY_FRAME : VP8_DELTA_FRAME
  return length < size ? null : size
}

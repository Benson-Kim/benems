import { UserFacingError } from '@/lib/errors'
import type { Bytes } from './bytes'

const PICTURES = ['image/jpeg', 'image/png', 'image/webp']
const PDF = 'application/pdf'
export const FILE_TYPES = [...PICTURES, PDF].join(',')
export const MOST_FILES = 10
const MOST_BYTES = 16 * 1024 * 1024
const LONGEST_SIDE = 2560
const QUALITY = 0.85

/** The size a picture is drawn at: no side longer than the limit, and never enlarged. */
export function fitted(width: number, height: number): { width: number; height: number } {
  const scale = Math.min(1, LONGEST_SIDE / Math.max(width, height))
  return { width: Math.max(1, Math.round(width * scale)), height: Math.max(1, Math.round(height * scale)) }
}

/** Draws the picture anew. What a camera writes beside it, such as where it was taken, is not drawn and so is left behind. */
async function redrawn(file: Blob): Promise<Blob> {
  const picture = await createImageBitmap(file, { imageOrientation: 'from-image' }).catch(() => {
    throw new UserFacingError('This picture cannot be read. Choose another one.')
  })
  try {
    const { width, height } = fitted(picture.width, picture.height)
    const canvas = new OffscreenCanvas(width, height)
    const context = canvas.getContext('2d')
    if (!context) throw new UserFacingError('This browser cannot prepare pictures. Send it from another one.')
    const type = file.type === 'image/png' ? 'image/png' : 'image/jpeg'
    if (type === 'image/jpeg') {
      // A JPEG has nothing see-through, and would show such parts black
      context.fillStyle = '#fff'
      context.fillRect(0, 0, width, height)
    }
    context.drawImage(picture, 0, 0, width, height)
    return await canvas.convertToBlob({ type, quality: QUALITY })
  } finally {
    picture.close()
  }
}

/** What is sent in place of the file somebody chose. */
export async function prepared(file: File): Promise<Bytes> {
  const isPicture = PICTURES.includes(file.type)
  if (!isPicture && file.type !== PDF) throw new UserFacingError('Choose a JPEG, PNG or WebP picture, or a PDF.')
  if (!isPicture && file.size > MOST_BYTES) throw new UserFacingError('Choose a file of up to 16 MB.')
  return new Uint8Array(await (isPicture ? await redrawn(file) : file).arrayBuffer())
}

import { afterEach, describe, expect, it, vi } from 'vitest'
import { fitted, prepared } from './pictures'

afterEach(() => vi.unstubAllGlobals())

describe('preparing a file to send', () => {
  it('makes a large picture smaller and leaves a small one its size', () => {
    expect(fitted(5120, 2560)).toEqual({ width: 2560, height: 1280 })
    expect(fitted(640, 480)).toEqual({ width: 640, height: 480 })
    expect(fitted(9000, 1)).toEqual({ width: 2560, height: 1 })
  })

  it('sends a picture drawn anew, never the bytes that were chosen', async () => {
    const drawImage = vi.fn()
    vi.stubGlobal('createImageBitmap', vi.fn(async () => ({ width: 10, height: 10, close: vi.fn() })))
    vi.stubGlobal(
      'OffscreenCanvas',
      class {
        getContext = () => ({ drawImage, fillRect: vi.fn() })
        convertToBlob = async () => new Blob(['drawn'])
      },
    )
    const sent = await prepared(new File(['taken at 1.2921 S'], 'a.jpg', { type: 'image/jpeg' }))
    expect(new TextDecoder().decode(sent)).toBe('drawn')
    expect(drawImage).toHaveBeenCalledOnce()
  })

  it('refuses other kinds of file, and a PDF that is too large', async () => {
    await expect(prepared(new File(['x'], 'a.svg', { type: 'image/svg+xml' }))).rejects.toThrow('Choose a JPEG')
    await expect(prepared(new File([new Uint8Array(16 * 1024 * 1024 + 1)], 'a.pdf', { type: 'application/pdf' }))).rejects.toThrow('16 MB')
  })
})

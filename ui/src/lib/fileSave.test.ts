import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { UserFacingError } from './errors'
import { pendingDownloadUrls, REVOKE_AFTER_MS, safeFileName, triggerDownload } from './fileSave'
import { runSessionTeardown } from './sessionTeardown'

describe('safeFileName', () => {
  it('removes bidirectional controls that disguise an extension', () => {
    expect(safeFileName('invoice\u202Efdp.exe')).toBe('invoicefdp.exe')
    expect(safeFileName('a\u2066b\u2069c\u202Ad.pdf')).toBe('abcd.pdf')
  })

  it('removes control characters and replaces path separators and reserved characters', () => {
    expect(safeFileName('../../etc/passwd')).toBe('-..-etc-passwd')
    expect(safeFileName('a\u0000b\nc<d>:e"f|g?h*i\\j.csv')).toBe('abc-d--e-f-g-h-i-j.csv')
  })

  it('falls back when nothing usable is left and guards reserved device names', () => {
    expect(safeFileName('\u202E\u0000 . ')).toBe('download')
    expect(safeFileName('CON.csv')).toBe('_CON.csv')
  })

  it('shortens a long name by code point, keeping the extension and trimming the cut', () => {
    const long = safeFileName(`${'a'.repeat(200)}.pdf`)
    expect(long).toBe(`${'a'.repeat(146)}.pdf`)

    const emoji = safeFileName(`${'\u{1F600}'.repeat(200)}.csv`)
    expect(Array.from(emoji)).toHaveLength(150)
    expect(emoji.endsWith('.csv')).toBe(true)
    expect(emoji).not.toMatch(/[\uD800-\uDBFF](?![\uDC00-\uDFFF])/)

    // The cut lands on spaces and dots, which are trimmed rather than left before the extension
    expect(safeFileName(`${'b'.repeat(140)}${' .'.repeat(20)}.json`)).toBe(`${'b'.repeat(140)}.json`)
    expect(safeFileName('c'.repeat(160))).toBe('c'.repeat(150))
  })
})

describe('triggerDownload', () => {
  const created: string[] = []
  let click: ReturnType<typeof vi.fn>
  let lastLink: { download: string; href: string; remove: () => void } | null

  beforeEach(() => {
    vi.useFakeTimers()
    let n = 0
    created.length = 0
    lastLink = null
    vi.spyOn(URL, 'createObjectURL').mockImplementation(() => {
      const url = `blob:test/${n++}`
      created.push(url)
      return url
    })
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined)
    click = vi.fn()
    const link = { href: '', download: '', rel: '', style: { display: '' }, click, remove: vi.fn() }
    vi.stubGlobal('document', {
      createElement: () => {
        lastLink = link
        return link
      },
      body: { appendChild: vi.fn() },
    })
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('refuses a content type outside the allowlist without creating a URL', () => {
    expect(() => triggerDownload('x.html', new Blob(['<b>'], { type: 'text/html' }))).toThrow(UserFacingError)
    expect(() => triggerDownload('x', new Blob(['x']))).toThrow(UserFacingError)
    expect(created).toEqual([])
  })

  it('sanitises the file name and revokes the URL once the browser has had time to read it', () => {
    triggerDownload('re\u202Eport.csv', new Blob(['a'], { type: 'text/csv;charset=utf-8' }))
    expect(lastLink?.download).toBe('report.csv')
    expect(click).toHaveBeenCalledOnce()
    expect(pendingDownloadUrls()).toBe(1)
    vi.advanceTimersByTime(9_999)
    expect(URL.revokeObjectURL).not.toHaveBeenCalled()
    vi.advanceTimersByTime(1)
    expect(URL.revokeObjectURL).toHaveBeenCalledWith(created[0])
    expect(pendingDownloadUrls()).toBe(0)
  })

  it('removes the link and still schedules revocation when the click throws', () => {
    click.mockImplementation(() => {
      throw new Error('blocked')
    })
    expect(() => triggerDownload('a.pdf', new Blob(['%PDF-'], { type: 'application/pdf' }))).toThrow('blocked')
    expect(lastLink?.remove).toHaveBeenCalled()
    vi.advanceTimersByTime(REVOKE_AFTER_MS)
    expect(URL.revokeObjectURL).toHaveBeenCalledWith(created[0])
  })

  it('revokes every outstanding URL when the session changes', () => {
    triggerDownload('a.json', new Blob(['{}'], { type: 'application/json' }))
    triggerDownload('b.json', new Blob(['{}'], { type: 'application/json' }))
    runSessionTeardown()
    expect(URL.revokeObjectURL).toHaveBeenCalledTimes(2)
    expect(pendingDownloadUrls()).toBe(0)
    vi.advanceTimersByTime(REVOKE_AFTER_MS)
    expect(URL.revokeObjectURL).toHaveBeenCalledTimes(2)
  })
})

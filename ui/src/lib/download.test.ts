import { afterEach, describe, expect, it, vi } from 'vitest'
import { authApi } from './authApi'
import { buildDownload, downloadAs, downloadFormats, fileSlug, fitText, saveBlob, saveOwnFile, toPdf, type DownloadDoc } from './download'
import { StepUpRequiredError } from './errors'
import { downloadMimeAllowlist, triggerDownload } from './fileSave'

vi.mock('./fileSave', async (original) => ({ ...(await original<typeof import('./fileSave')>()), triggerDownload: vi.fn() }))

describe('download utilities', () => {
  it('falls back to "export" when fileSlug receives punctuation or non-ASCII text', () => {
    expect(fileSlug('Beneficiary Report 2026!')).toBe('beneficiary-report-2026')
    expect(fileSlug('---')).toBe('export')
    expect(fileSlug('日本語')).toBe('export')
  })

  it('sanitizes control characters in PDF titles/headers and writes valid PDF framing', () => {
    const doc: DownloadDoc = {
      title: 'Line 1\nLine 2\r(Injected)',
      subtitle: 'Sub\tTitle',
      fileBase: 'test',
      table: { header: ['Col\nA'], rows: [['Val 1']] },
    }
    const bytes = toPdf(doc)
    const text = new TextDecoder('latin1').decode(bytes)
    expect(text.startsWith('%PDF-1.4\n')).toBe(true)
    expect(text.endsWith('%%EOF\n')).toBe(true)
    expect(text).toContain('(Line 1 Line 2 \\(Injected\\))')
    expect(text).toContain('(Col A)')
  })

  it('offers PDF, CSV and JSON and no word-processor file', () => {
    expect(Object.keys(downloadFormats)).toEqual(['pdf', 'csv', 'json'])
    expect(downloadMimeAllowlist.has('application/msword')).toBe(false)
  })

  it('sanitizes fileBase in buildDownload against path traversal', () => {
    const { fileName } = buildDownload(
      { title: 'T', fileBase: '../../etc/passwd', table: { header: ['A'], rows: [['1']] } },
      'csv',
    )
    expect(fileName).toBe('etc-passwd.csv')
  })
})

describe('download files escape cell content and fit their layout', () => {
  it('starts a CSV download with a byte order mark', async () => {
    const doc: DownloadDoc = { title: 'T', fileBase: 't', table: { header: ['A'], rows: [['1']] } }
    const bytes = new Uint8Array(await buildDownload(doc, 'csv').blob.arrayBuffer())
    expect([...bytes.slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf])
  })

  it('prints raw C1 control characters in a PDF as "?" and keeps WinAnsi marks', () => {
    const text = new TextDecoder('latin1').decode(
      toPdf({ title: 'T', fileBase: 't', table: { header: ['A'], rows: [['x\u0085y\u0081z \u2014']] } }),
    )
    // The decoder reads bytes as windows-1252, so the em dash byte 0x97 comes back as U+2014
    expect(text).toContain('(x?y?z \u2014)')
  })

  it('never splits an astral character when shortening a PDF cell', () => {
    // At 0.556 em by 10 pt, three characters plus the ellipsis fit in 25 pt, which is 6 UTF-16 units: a cut by
    // unit or a width measured by unit would give one and a half emoji or one emoji
    const fitted = fitText('\u{1F600}'.repeat(400), 25, 10)
    expect(fitted).toBe(`${'\u{1F600}'.repeat(3)}…`)
    expect(fitted).not.toMatch(/[\uD800-\uDBFF](?![\uDC00-\uDFFF])/)

    // In the PDF each emoji is one unmappable character, printed as one "?" before the ellipsis byte
    const text = new TextDecoder('latin1').decode(
      toPdf({ title: 'T', fileBase: 't', table: { header: ['A'], rows: [['\u{1F600}'.repeat(400)]] } }),
    )
    const printed = /\((\?+)\u2026\)/.exec(text)
    expect(printed).not.toBeNull()
    expect(printed?.[1].length).toBe(Math.floor((842 - 72 - 12) / (0.556 * 8)) - 1)
  })

  it('fits a very long PDF cell to its column', () => {
    const fitted = fitText(`${'a'.repeat(1949)} `.repeat(20), 100, 8)
    // 0.556 em by 8 pt: 21 characters and the ellipsis take 97.9 pt, a 22nd would pass 100
    expect(fitted).toBe(`${'a'.repeat(21)}…`)
    expect(fitText('short', 100, 8)).toBe('short')
    expect(fitText('abc', 0, 8)).toBe('…')
  })

  it('drops trailing spaces before the ellipsis', () => {
    expect(fitText(`${'a'.repeat(20)} ${'b'.repeat(40)}`, 100, 8)).toBe(`${'a'.repeat(20)}…`)
  })

  it('puts a multiline title and subtitle on one line in the PDF', () => {
    const text = new TextDecoder('latin1').decode(
      toPdf({ title: '  Report\n\nTitle ', subtitle: 'a\tb\r\nc', fileBase: 't', table: { header: ['A'], rows: [] } }),
    )
    expect(text).toContain('(Report Title)')
    expect(text).toContain('(a b c)')
  })
})

describe('download step-up', () => {
  const doc: DownloadDoc = { title: 'Roster', fileBase: 'roster', table: { header: ['Name'], rows: [['Asha']] } }
  const blob = new Blob(['{}'], { type: 'application/json' })

  afterEach(() => {
    authApi.clearStepUp()
    vi.mocked(triggerDownload).mockClear()
  })

  it('refuses a records download without a recent step-up and saves nothing', () => {
    authApi.clearStepUp()
    expect(() => downloadAs(doc, 'csv')).toThrow(StepUpRequiredError)
    expect(() => saveBlob('roster.json', blob)).toThrow(StepUpRequiredError)
    expect(triggerDownload).not.toHaveBeenCalled()
  })

  it('saves a records download once the step-up window is open', async () => {
    await authApi.verifyStepUp({ kind: 'totp', code: '123456' })
    downloadAs(doc, 'csv')
    expect(triggerDownload).toHaveBeenCalledWith('roster.csv', expect.any(Blob))
  })

  it("saves the user's own file without a step-up", () => {
    authApi.clearStepUp()
    saveOwnFile('codes.json', blob)
    expect(triggerDownload).toHaveBeenCalledWith('codes.json', blob)
  })
})

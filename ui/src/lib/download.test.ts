import { describe, expect, it } from 'vitest'
import { buildDownload, fileSlug, toPdf, toWordHtml, type DownloadDoc } from './download'

describe('download utilities', () => {
  it('falls back to "export" when fileSlug receives punctuation or non-ASCII text', () => {
    expect(fileSlug('Beneficiary Report 2026!')).toBe('beneficiary-report-2026')
    expect(fileSlug('---')).toBe('export')
    expect(fileSlug('日本語')).toBe('export')
  })

  it('escapes HTML special characters including apostrophes in toWordHtml', () => {
    const doc: DownloadDoc = {
      title: `Grace's <Report> & "Notes"`,
      fileBase: 'report',
      table: { header: ['Field', 'Value'], rows: [['Note', `O'Brien <script>`]] },
    }
    const html = toWordHtml(doc)
    expect(html).toContain('Grace&#39;s &lt;Report&gt; &amp; &quot;Notes&quot;')
    expect(html).toContain('O&#39;Brien &lt;script&gt;')
    expect(html).not.toContain('<script>')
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

  it('sanitizes fileBase in buildDownload against path traversal', () => {
    const { fileName } = buildDownload(
      { title: 'T', fileBase: '../../etc/passwd', table: { header: ['A'], rows: [['1']] } },
      'csv',
    )
    expect(fileName).toBe('etc-passwd.csv')
  })
})

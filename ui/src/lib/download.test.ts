import { describe, expect, it } from 'vitest'
import { buildDownload, toJson, toPdf, toWordHtml, type DownloadDoc } from './download'

const doc: DownloadDoc = {
  title: 'Roster (2026)',
  subtitle: 'As of 19 Dec – draft',
  fileBase: 'roster',
  table: { header: ['Name', 'Score'], rows: [['Asha <b>', 3], ['Baraka', null]] },
}

const latin1 = (bytes: Uint8Array) => Array.from(bytes, (b) => String.fromCharCode(b)).join('')

describe('download formats', () => {
  it('writes JSON as one object per row, keyed by header', () => {
    expect(JSON.parse(toJson(doc.table))).toEqual([
      { Name: 'Asha <b>', Score: 3 },
      { Name: 'Baraka', Score: null },
    ])
  })

  it('escapes cell text in the Word document', () => {
    const html = toWordHtml(doc)
    expect(html).toContain('<td>Asha &lt;b&gt;</td>')
    expect(html).toContain('<h1>Roster (2026)</h1>')
  })

  it('writes a PDF whose cross-reference offsets point at its objects', () => {
    const pdf = latin1(toPdf(doc))
    expect(pdf.startsWith('%PDF-1.4')).toBe(true)
    expect(pdf.trimEnd().endsWith('%%EOF')).toBe(true)
    const xrefAt = Number(pdf.match(/startxref\n(\d+)/)?.[1])
    expect(pdf.slice(xrefAt, xrefAt + 4)).toBe('xref')
    const offsets = [...pdf.slice(xrefAt).matchAll(/^(\d{10}) 00000 n $/gm)].map((m) => Number(m[1]))
    offsets.forEach((offset, i) => expect(pdf.slice(offset).startsWith(`${i + 1} 0 obj`)).toBe(true))
    // Brackets are escaped, the en dash maps to its WinAnsi byte
    expect(pdf).toContain('(Roster \\(2026\\))')
    expect(pdf).toContain('Dec \x96 draft')
  })

  it('splits long tables over pages', () => {
    const rows = Array.from({ length: 80 }, (_, i) => [`Row ${i}`, i])
    const pdf = latin1(toPdf({ ...doc, table: { header: ['Name', 'Score'], rows } }))
    expect(pdf).toMatch(/\/Count [3-9]/)
    expect(pdf).toContain('Page 1 of')
  })

  it('names files by format', () => {
    expect(buildDownload(doc, 'word').fileName).toBe('roster.doc')
    expect(buildDownload(doc, 'csv').fileName).toBe('roster.csv')
  })
})

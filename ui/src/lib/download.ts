import { authApi } from './authApi'
import { neutralizeFormula, toCsv, type CsvTable, type CsvValue } from './csv'
import { assertAllowed } from './permissions'
import { signedInUser } from './session'
import { triggerDownload } from './fileSave'

export type DownloadFormat = 'pdf' | 'csv' | 'word' | 'json'

export const downloadFormats: Record<DownloadFormat, { label: string; ext: string; mime: string }> = {
  pdf: { label: 'PDF', ext: 'pdf', mime: 'application/pdf' },
  csv: { label: 'CSV', ext: 'csv', mime: 'text/csv;charset=utf-8' },
  word: { label: 'Word', ext: 'doc', mime: 'application/msword' },
  json: { label: 'JSON', ext: 'json', mime: 'application/json' },
}

/** Tables offer every format; a single record leaves out CSV. */
export const tableFormats: DownloadFormat[] = ['pdf', 'csv', 'word', 'json']
export const recordFormats: DownloadFormat[] = ['pdf', 'word', 'json']

/** What a download contains: a title for PDF and Word, a file name without extension, and the data. */
export interface DownloadDoc {
  title: string
  fileBase: string
  table: CsvTable
  subtitle?: string
}

/** A record as a two-column Field / Value table. */
export function recordTable(fields: Record<string, CsvValue>): CsvTable {
  return { header: ['Field', 'Value'], rows: Object.entries(fields) }
}

export const fileSlug = (text: string) =>
  text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-|-$/g, '') || 'export'

const text = (value: CsvValue) => (value === null ? '' : String(value))

export function toJson({ header, rows }: CsvTable): string {
  const objects = rows.map((row) => Object.fromEntries(header.map((h, i) => [h, row[i] ?? null])))
  return JSON.stringify(objects, null, 2)
}

const wordCell = (value: CsvValue) => (typeof value === 'string' ? neutralizeFormula(value) : text(value))

const escapeHtml = (value: string) =>
  value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;')

/** An HTML document Word opens as a .doc, with the title and a bordered table. */
export function toWordHtml({ title, subtitle, table }: DownloadDoc): string {
  // Word tables are often pasted into a spreadsheet, so formula-like text is neutralized like CSV cells
  const head = table.header.map((h) => `<th>${escapeHtml(neutralizeFormula(h))}</th>`).join('')
  const body = table.rows
    .map((row) => `<tr>${table.header.map((_, i) => `<td>${escapeHtml(wordCell(row[i] ?? null))}</td>`).join('')}</tr>`)
    .join('')
  return `<html xmlns:o="urn:schemas-microsoft-com:office:office" xmlns:w="urn:schemas-microsoft-com:office:word">
<head><meta charset="utf-8"><title>${escapeHtml(title)}</title>
<style>
body { font-family: Calibri, Arial, sans-serif; font-size: 10pt; color: #141414; }
h1 { font-size: 16pt; margin: 0 0 4pt; }
p { color: #666666; margin: 0 0 12pt; }
table { border-collapse: collapse; width: 100%; }
th, td { border: 1px solid #D9D9D9; padding: 4pt 6pt; text-align: left; vertical-align: top; }
th { background: #F7F7F7; font-weight: bold; }
</style></head>
<body><h1>${escapeHtml(title)}</h1>${subtitle ? `<p>${escapeHtml(subtitle)}</p>` : ''}
<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></body></html>`
}

// PDF: a small writer for a titled table on A4 landscape pages, using the
// standard Helvetica fonts so no font has to be embedded

const winAnsi: Record<string, number> = {
  '€': 0x80, '‚': 0x82, '„': 0x84, '…': 0x85, '‘': 0x91, '’': 0x92, '“': 0x93, '”': 0x94, '•': 0x95, '–': 0x96, '—': 0x97,
}

/** One byte per character: Latin-1 as is, a few typographic marks mapped, anything else as "?". */
function pdfByte(ch: string): string {
  const mapped = winAnsi[ch]
  if (mapped) return String.fromCharCode(mapped)
  const code = ch.charCodeAt(0)
  if (code < 0x20 || code === 0x7f) return ' '
  // 0x80 to 0x9F are typographic marks in WinAnsi, so a raw C1 control there would print as one
  if (code >= 0x80 && code <= 0x9f) return '?'
  return code < 256 ? ch : '?'
}

const pdfString = (value: string) =>
  `(${Array.from(value, pdfByte)
    .join('')
    .replace(/[\\()]/g, (c) => `\\${c}`)})`

/** Approximate Helvetica advance width, in ems. */
function charWidth(ch: string, bold: boolean): number {
  let w = 0.556
  if (/[ijlI.,:;'|!`]/.test(ch)) w = 0.278
  else if (/[ frt()\-[\]/"]/.test(ch)) w = 0.333
  else if (/[mwMW]/.test(ch)) w = 0.889
  else if (/[A-Z]/.test(ch)) w = 0.667
  else if (/[sczJ]/.test(ch)) w = 0.5
  return bold ? w * 1.06 : w
}

const textWidth = (value: string, size: number, bold = false) =>
  Array.from(value).reduce((sum, ch) => sum + charWidth(ch, bold), 0) * size

/** Shortens text to a width with a trailing ellipsis, in one pass over its characters. */
export function fitText(value: string, width: number, size: number, bold = false): string {
  // Measured and cut by code point so an emoji or other astral character is never split into a lone surrogate
  const chars = Array.from(value)
  const widths = chars.map((ch) => charWidth(ch, bold) * size)
  if (widths.reduce((sum, w) => sum + w, 0) <= width) return value
  const budget = width - charWidth('…', bold) * size
  let used = 0
  let kept = 0
  while (kept < chars.length && used + widths[kept] <= budget) used += widths[kept++]
  return `${chars.slice(0, kept).join('').trimEnd()}…`
}

const page = { width: 842, height: 595, margin: 36 }
const size = { title: 14, subtitle: 9, cell: 8 }
const rowHeight = 16

const oneLine = (value: string) => value.replace(/\s+/g, ' ').trim()

export function toPdf(doc: DownloadDoc): Uint8Array {
  const { table } = doc
  const title = oneLine(doc.title)
  const subtitle = doc.subtitle === undefined ? undefined : oneLine(doc.subtitle)
  const usable = page.width - page.margin * 2
  const cells = table.rows.map((row) => table.header.map((_, i) => text(row[i] ?? null).replace(/\s+/g, ' ')))

  // Columns share the width by the length of their content, capped so one long column cannot starve the rest
  const natural = table.header.map((h, i) => {
    let widest = textWidth(h, size.cell, true)
    for (const row of cells) {
      const w = textWidth(row[i], size.cell)
      if (w > widest) widest = w
    }
    return Math.min(widest + 12, usable * 0.45)
  })
  const totalNatural = natural.reduce((a, b) => a + b, 0)
  const scale = totalNatural > 0 ? usable / totalNatural : 1
  const widths = natural.map((w) => w * scale)

  const top = page.height - page.margin
  const firstRowY = top - 22 - (subtitle ? 16 : 0) - rowHeight
  const perPage = Math.max(1, Math.floor((firstRowY - page.margin - 20) / rowHeight))
  const pageCount = Math.max(1, Math.ceil(cells.length / perPage))

  const streams: string[] = []
  for (let p = 0; p < pageCount; p++) {
    const ops: string[] = []
    const write = (value: string, x: number, y: number, font: 'F1' | 'F2', pt: number, grey = false) =>
      ops.push(`${grey ? '0.4 0.4 0.4' : '0.08 0.08 0.08'} rg BT /${font} ${pt} Tf ${x.toFixed(2)} ${y.toFixed(2)} Td ${pdfString(value)} Tj ET`)

    write(fitText(title, usable, size.title, true), page.margin, top - size.title, 'F2', size.title)
    if (subtitle) write(fitText(subtitle, usable, size.subtitle), page.margin, top - size.title - 16, 'F1', size.subtitle, true)

    // Header band
    let y = firstRowY
    ops.push(`0.969 0.969 0.969 rg ${page.margin} ${y - 5} ${usable} ${rowHeight} re f`)
    let x = page.margin
    table.header.forEach((h, i) => {
      write(fitText(h, Math.max(0, widths[i] - 12), size.cell, true), x + 6, y, 'F2', size.cell)
      x += widths[i]
    })

    // Rows, each with a hairline under it
    ops.push('0.851 0.851 0.851 RG 0.5 w')
    for (const row of cells.slice(p * perPage, (p + 1) * perPage)) {
      ops.push(`${page.margin} ${(y - 5).toFixed(2)} m ${page.margin + usable} ${(y - 5).toFixed(2)} l S`)
      y -= rowHeight
      x = page.margin
      row.forEach((value, i) => {
        write(fitText(value, Math.max(0, widths[i] - 12), size.cell), x + 6, y, 'F1', size.cell)
        x += widths[i]
      })
    }
    if (cells.length === 0) write('No records.', page.margin + 6, y - rowHeight, 'F1', size.cell, true)

    write(`Page ${p + 1} of ${pageCount}`, page.margin, page.margin - 14, 'F1', 7.5, true)
    streams.push(ops.join('\n'))
  }

  // Objects: 1 catalog, 2 page tree, 3 and 4 fonts, then a page and its content stream for each page
  const objects: string[] = []
  const pageIds = streams.map((_, i) => 5 + i * 2)
  objects[1] = '<< /Type /Catalog /Pages 2 0 R >>'
  objects[2] = `<< /Type /Pages /Kids [${pageIds.map((id) => `${id} 0 R`).join(' ')}] /Count ${pageIds.length} >>`
  objects[3] = '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>'
  objects[4] = '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>'
  streams.forEach((stream, i) => {
    const id = pageIds[i]
    objects[id] =
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${page.width} ${page.height}] ` +
      `/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents ${id + 1} 0 R >>`
    objects[id + 1] = `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`
  })

  // Every character is one byte, so string offsets are byte offsets
  let out = '%PDF-1.4\n%\xe2\xe3\xcf\xd3\n'
  const offsets: number[] = []
  for (let id = 1; id < objects.length; id++) {
    offsets[id] = out.length
    out += `${id} 0 obj\n${objects[id]}\nendobj\n`
  }
  const xref = out.length
  out += `xref\n0 ${objects.length}\n0000000000 65535 f \n`
  for (let id = 1; id < objects.length; id++) out += `${String(offsets[id]).padStart(10, '0')} 00000 n \n`
  out += `trailer\n<< /Size ${objects.length} /Root 1 0 R /Info << /Title ${pdfString(title)} >> >>\nstartxref\n${xref}\n%%EOF\n`

  return Uint8Array.from(out, (ch) => ch.charCodeAt(0))
}

export function buildDownload(doc: DownloadDoc, format: DownloadFormat): { fileName: string; blob: Blob } {
  const { ext, mime } = downloadFormats[format]
  const fileName = `${fileSlug(doc.fileBase)}.${ext}`
  switch (format) {
    case 'csv':
      return { fileName, blob: new Blob(['\uFEFF', toCsv(doc.table)], { type: mime }) }
    case 'json':
      return { fileName, blob: new Blob([toJson(doc.table)], { type: mime }) }
    case 'word':
      return { fileName, blob: new Blob(['\uFEFF', toWordHtml(doc)], { type: mime }) }
    case 'pdf':
      return { fileName, blob: new Blob([toPdf(doc) as BlobPart], { type: mime }) }
  }
}

/** Every file built from records holds personal data, so it needs export permission and a recent step-up. */
function assertMayDownload() {
  assertAllowed(signedInUser, 'export.request')
  authApi.assertRecentStepUp()
}

export function saveBlob(fileName: string, blob: Blob) {
  assertMayDownload()
  triggerDownload(fileName, blob)
}

/** Saves a file that belongs to the user themself (such as their recovery codes); no export permission or step-up involved. */
export function saveOwnFile(fileName: string, blob: Blob) {
  triggerDownload(fileName, blob)
}

export function downloadAs(doc: DownloadDoc, format: DownloadFormat) {
  assertMayDownload()
  const { fileName, blob } = buildDownload(doc, format)
  saveBlob(fileName, blob)
}

/** A stored document's details: name, category, who uploaded it, when, and its size. */
export interface DocumentLike {
  name: string
  category: string
  uploadedBy: string
  date: string
  size: string
}

export function documentDetails(doc: DocumentLike): DownloadDoc {
  return {
    title: doc.name,
    subtitle: 'Document details',
    fileBase: `${fileSlug(doc.name.replace(/\.[a-z0-9]{2,4}$/i, ""))}-details`,
    table: recordTable({ Name: doc.name, Category: doc.category, 'Uploaded by': doc.uploadedBy, Date: doc.date, 'File size': doc.size }),
  }
}

import { safeFileName } from './fileSave'

export type UploadKind = 'pdf' | 'png' | 'jpeg' | 'webp' | 'xlsx' | 'csv' | 'text'

interface KindRule {
  label: string
  extensions: readonly string[]
  mimes: readonly string[]
  /** Checks the leading bytes of the file; text kinds check that the start is not binary. */
  matches: (head: Uint8Array) => boolean
}

const startsWith = (head: Uint8Array, bytes: readonly number[], offset = 0) =>
  head.length >= offset + bytes.length && bytes.every((b, i) => head[offset + i] === b)

const ascii = (text: string) => Array.from(text, (ch) => ch.charCodeAt(0))

/** An old Office binary (such as a macro-carrying .xls) renamed to look like text. */
const oleCompound = [0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1]

const isTextControl = (code: number) => code === 0 || (code < 0x20 && code !== 0x09 && code !== 0x0a && code !== 0x0d)

/**
 * Text saved as UTF-16 (Excel's "Unicode text" export) starts with a byte order mark and holds a
 * zero byte in every ASCII character, so it is judged by its 16-bit characters instead.
 */
function looksLikeUtf16(head: Uint8Array): boolean {
  const littleEndian = startsWith(head, [0xff, 0xfe])
  if (!littleEndian && !startsWith(head, [0xfe, 0xff])) return false
  for (let i = 2; i + 1 < head.length; i += 2) {
    const unit = littleEndian ? head[i] | (head[i + 1] << 8) : (head[i] << 8) | head[i + 1]
    if (isTextControl(unit)) return false
  }
  return true
}

const looksLikeText = (head: Uint8Array) =>
  looksLikeUtf16(head) || (!head.includes(0) && !startsWith(head, oleCompound) && !startsWith(head, ascii('PK\x03\x04')))

const rules: Record<UploadKind, KindRule> = {
  pdf: { label: 'PDF', extensions: ['.pdf'], mimes: ['application/pdf'], matches: (h) => startsWith(h, ascii('%PDF-')) },
  png: {
    label: 'PNG',
    extensions: ['.png'],
    mimes: ['image/png'],
    matches: (h) => startsWith(h, [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
  },
  jpeg: { label: 'JPG', extensions: ['.jpg', '.jpeg'], mimes: ['image/jpeg'], matches: (h) => startsWith(h, [0xff, 0xd8, 0xff]) },
  webp: {
    label: 'WebP',
    extensions: ['.webp'],
    mimes: ['image/webp'],
    matches: (h) => startsWith(h, ascii('RIFF')) && startsWith(h, ascii('WEBP'), 8),
  },
  xlsx: {
    label: 'XLSX',
    extensions: ['.xlsx'],
    mimes: ['application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'],
    // Any ZIP passes here: only the server can open the package and confirm it is a workbook
    // without macros or embedded objects
    matches: (h) => startsWith(h, ascii('PK\x03\x04')),
  },
  // Windows labels .csv files with the spreadsheet type, so that type is allowed here only for a
  // .csv name whose content is plain text
  csv: {
    label: 'CSV',
    extensions: ['.csv'],
    mimes: ['text/csv', 'application/csv', 'text/plain', 'application/vnd.ms-excel'],
    matches: looksLikeText,
  },
  text: { label: 'TXT', extensions: ['.txt'], mimes: ['text/plain'], matches: looksLikeText },
}

/** The value for an `<input type="file" accept>` that offers exactly these kinds. */
export function acceptFor(kinds: readonly UploadKind[]): string {
  return [...new Set(kinds.flatMap((k) => [...rules[k].extensions, ...rules[k].mimes]))].join(',')
}

export const kindLabels = (kinds: readonly UploadKind[]) => [...new Set(kinds.map((k) => rules[k].label))].join(', ')

/** Bidirectional controls and control characters are removed so a name cannot disguise its real extension. */
export const cleanUploadName = (name: string): string => safeFileName(name, 'upload')

export type UploadCheck = { ok: true; file: File; kind: UploadKind } | { ok: false; reason: string }

const baseMime = (type: string) => type.split(';')[0].trim().toLowerCase()

async function leadingBytes(file: File): Promise<Uint8Array> {
  return new Uint8Array(await file.slice(0, 16).arrayBuffer())
}

/**
 * Accepts a file only when its name, declared type and leading bytes all agree on one of the
 * allowed kinds. The returned file carries the cleaned name.
 */
export async function validateUpload(file: File, kinds: readonly UploadKind[]): Promise<UploadCheck> {
  const accepted = `Choose a ${kindLabels(kinds)} file.`
  if (file.size <= 0) return { ok: false, reason: 'This file is empty. Choose a valid file.' }
  const name = cleanUploadName(file.name)
  const lowerName = name.toLowerCase()
  const mime = baseMime(file.type)
  if (!mime) return { ok: false, reason: `This file's type could not be recognised. ${accepted}` }
  const kind = kinds.find((k) => rules[k].extensions.some((ext) => lowerName.endsWith(ext)) && rules[k].mimes.includes(mime))
  if (!kind) return { ok: false, reason: `Unsupported file format. ${accepted}` }
  let head: Uint8Array
  try {
    head = await leadingBytes(file)
  } catch {
    return { ok: false, reason: 'This file could not be read. Choose it again.' }
  }
  if (!rules[kind].matches(head)) {
    return { ok: false, reason: `This file is not a real ${rules[kind].label} file. ${accepted}` }
  }
  const cleaned = name === file.name ? file : new File([file], name, { type: file.type, lastModified: file.lastModified })
  return { ok: true, file: cleaned, kind }
}

/**
 * What a decrypted file really is. The server never saw it, so nothing about it has been checked: it is judged here by
 * its own bytes, and one that could be read as two kinds at once is refused.
 */
export type SafeFileType = 'image/png' | 'image/jpeg' | 'image/webp' | 'application/pdf'

const at = (bytes: Uint8Array, offset: number, expected: readonly number[]) =>
  bytes.length >= offset + expected.length && expected.every((byte, index) => bytes[offset + index] === byte)
const ascii = (text: string) => Array.from(text, (letter) => letter.charCodeAt(0))

export function identify(bytes: Uint8Array): SafeFileType | null {
  if (at(bytes, 0, [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])) return 'image/png'
  if (at(bytes, 0, [0xff, 0xd8, 0xff])) return 'image/jpeg'
  if (at(bytes, 0, ascii('RIFF')) && at(bytes, 8, ascii('WEBP'))) return 'image/webp'
  if (at(bytes, 0, ascii('%PDF-'))) return 'application/pdf'
  return null
}

/** Where the format itself says the file ends, or null when it does not end properly. */
function endOf(type: SafeFileType, bytes: Uint8Array): number | null {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  if (type === 'image/png') {
    for (let offset = 8; offset + 12 <= bytes.length; ) {
      const end = offset + 12 + view.getUint32(offset)
      if (at(bytes, offset + 4, ascii('IEND'))) return end
      offset = end
    }
    return null
  }
  if (type === 'image/webp') return 8 + view.getUint32(4, true) + (view.getUint32(4, true) % 2)
  if (type === 'image/jpeg') return at(bytes, bytes.length - 2, [0xff, 0xd9]) ? bytes.length : null
  const tail = latin(bytes.subarray(-1024))
  const last = tail.lastIndexOf('%%EOF')
  return last >= 0 && /^\s*$/.test(tail.slice(last + 5)) ? bytes.length : null
}

function latin(bytes: Uint8Array): string {
  let text = ''
  for (let offset = 0; offset < bytes.length; offset += 0x8000) text += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000))
  return text
}

const EDGE = 4096
/** The end record of a ZIP archive may be followed by a comment of up to this length. */
const ZIP_TAIL = 22 + 0xffff
const MARKUP = /<(?:!doctype\s+html|html|head|body|script|svg|iframe|\?xml|\?php)/i

function holdsArchive(bytes: Uint8Array): boolean {
  const tail = latin(bytes.subarray(-ZIP_TAIL))
  return tail.includes('PK\x05\x06') || tail.includes('PK\x06\x06') || tail.includes('PK\x06\x07')
}

const hasMarkup = (bytes: Uint8Array) => MARKUP.test(latin(bytes.subarray(0, EDGE))) || MARKUP.test(latin(bytes.subarray(-EDGE)))

/** What a PDF could run or fetch by itself. Passing does not prove a file harmless, so a PDF is only ever saved and never shown. */
const ACTIVE_PDF = /\/(?:JavaScript|Launch|EmbeddedFiles?|RichMedia)(?![A-Za-z0-9])/
/** Names this short turn up by chance in the compressed parts of a harmless file, so what has to follow them counts too. */
const SHORT_NAMES = /\/(?:JS|XFA|AA)(?:[\s\0]*[(<[%]|[\s\0]+\d)/
/** What happens when the file is opened. Going to a page is how many programs say where it starts. */
const ON_OPENING = /\/OpenAction[\s\0]*(?:(\[)|(\d+)[\s\0]+(\d+)[\s\0]+R|<<([^>]*)>>)?/g
const GOES_TO_PAGE = /\/S[\s\0]*\/GoTo(?![A-Za-z0-9])/

function opensQuietly(text: string): boolean {
  return [...text.matchAll(ON_OPENING)].every(([, place, number, generation, action]) => {
    if (place) return true
    if (action !== undefined) return GOES_TO_PAGE.test(action)
    if (number === undefined) return false
    const start = text.search(new RegExp(`(?<!\\d)${number}[\\s\\0]+${generation}[\\s\\0]+obj`))
    const target = start < 0 ? '' : text.slice(start, text.indexOf('endobj', start))
    return /obj[\s\0]*\[/.test(target) || GOES_TO_PAGE.test(target)
  })
}

function isActivePdf(bytes: Uint8Array): boolean {
  // A name may be written with hex escapes, so those are read first
  const text = latin(bytes).replace(/#([0-9a-fA-F]{2})/g, (_, code: string) => String.fromCharCode(Number.parseInt(code, 16)))
  return ACTIVE_PDF.test(text) || SHORT_NAMES.test(text) || !opensQuietly(text)
}

export type Inspection = { safe: true; type: SafeFileType } | { safe: false; reason: string }

const refused = (reason: string): Inspection => ({ safe: false, reason })

export function inspect(bytes: Uint8Array): Inspection {
  const type = identify(bytes)
  if (type === null) return refused('Only pictures and PDF files can be opened here.')
  if (endOf(type, bytes) !== bytes.length) return refused('This file is damaged, or something was added to it.')
  if (holdsArchive(bytes)) return refused('This file hides an archive.')
  // Metadata of a picture and of a PDF is written as XML, so in a PDF only markup at its edges counts
  if (hasMarkup(bytes)) return refused('This file hides a web page.')
  if (type === 'application/pdf' && isActivePdf(bytes)) return refused('This PDF could run something when it is opened.')
  return { safe: true, type }
}

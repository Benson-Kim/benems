import { describe, expect, it } from 'vitest'
import { acceptFor, cleanUploadName, validateUpload, type UploadKind } from './fileValidation'

const bytes = (...parts: (string | number[])[]) =>
  new Uint8Array(parts.flatMap((p) => (typeof p === 'string' ? Array.from(p, (c) => c.charCodeAt(0)) : p)))

const file = (content: Uint8Array, name: string, type: string) => new File([content as BlobPart], name, { type })

const documents: readonly UploadKind[] = ['pdf', 'jpeg', 'png', 'webp']
const imports: readonly UploadKind[] = ['xlsx', 'csv', 'text', 'pdf']

describe('validateUpload', () => {
  it.each([
    ['report.pdf', 'application/pdf', bytes('%PDF-1.7\n')],
    ['photo.png', 'image/png', bytes([0x89], 'PNG', [0x0d, 0x0a, 0x1a, 0x0a, 0, 0])],
    ['photo.JPG', 'image/jpeg', bytes([0xff, 0xd8, 0xff, 0xe0, 0, 0x10])],
    ['photo.webp', 'image/webp', bytes('RIFF', [0x24, 0, 0, 0], 'WEBPVP8 ')],
  ])('accepts a real %s', async (name, type, content) => {
    const check = await validateUpload(file(content, name, type), documents)
    expect(check.ok).toBe(true)
  })

  it('accepts a real spreadsheet and plain-text CSV', async () => {
    const xlsx = file(bytes('PK', [0x03, 0x04, 0x14, 0]), 'marks.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    expect((await validateUpload(xlsx, imports)).ok).toBe(true)
    const csv = file(bytes('Name,Score\r\nAsha,80'), 'marks.csv', 'application/vnd.ms-excel')
    expect((await validateUpload(csv, imports)).ok).toBe(true)
  })

  it('refuses a file whose bytes do not match its declared type', async () => {
    const fake = file(bytes('MZ', [0x90, 0, 3, 0]), 'invoice.pdf', 'application/pdf')
    const check = await validateUpload(fake, documents)
    expect(check).toEqual({ ok: false, reason: expect.stringMatching(/not a real PDF/) })
  })

  it('refuses a file with no declared type', async () => {
    const check = await validateUpload(file(bytes('%PDF-1.4'), 'a.pdf', ''), documents)
    expect(check.ok).toBe(false)
  })

  it('refuses a type outside the allowlist and an extension that disagrees with the type', async () => {
    expect((await validateUpload(file(bytes('<html>'), 'a.html', 'text/html'), documents)).ok).toBe(false)
    expect((await validateUpload(file(bytes('%PDF-1.4'), 'a.png', 'application/pdf'), documents)).ok).toBe(false)
  })

  it('refuses legacy .xls workbooks, even renamed to .csv', async () => {
    const ole = [0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1]
    expect((await validateUpload(file(bytes(ole), 'macros.xls', 'application/vnd.ms-excel'), imports)).ok).toBe(false)
    expect((await validateUpload(file(bytes(ole), 'macros.csv', 'application/vnd.ms-excel'), imports)).ok).toBe(false)
    expect(acceptFor(imports).split(',')).not.toContain('.xls')
  })

  it('refuses binary content posing as text', async () => {
    expect((await validateUpload(file(bytes('ab', [0], 'cd'), 'notes.txt', 'text/plain'), imports)).ok).toBe(false)
  })

  it('accepts UTF-16 text and CSV that start with a byte order mark', async () => {
    const utf16 = (text: string, littleEndian: boolean) =>
      bytes(littleEndian ? [0xff, 0xfe] : [0xfe, 0xff], Array.from(text).flatMap((ch) => {
        const code = ch.charCodeAt(0)
        return littleEndian ? [code & 0xff, code >> 8] : [code >> 8, code & 0xff]
      }))
    expect((await validateUpload(file(utf16('Name,Score\r\nAsha,80', true), 'marks.csv', 'text/csv'), imports)).ok).toBe(true)
    expect((await validateUpload(file(utf16('Name\tScore\r\nAsha\t80', false), 'marks.txt', 'text/plain'), imports)).ok).toBe(true)
    expect((await validateUpload(file(utf16('Grac\u00e9 \u20ac', true), 'names.csv', 'text/csv'), imports)).ok).toBe(true)
  })

  it('refuses binary content behind a UTF-16 byte order mark', async () => {
    const nulUnit = bytes([0xff, 0xfe], 'a', [0], [0, 0], 'b', [0])
    expect((await validateUpload(file(nulUnit, 'notes.txt', 'text/plain'), imports)).ok).toBe(false)
    const controlUnit = bytes([0xfe, 0xff], [0, 0x41], [0, 0x01], [0, 0x42])
    expect((await validateUpload(file(controlUnit, 'marks.csv', 'text/csv'), imports)).ok).toBe(false)
  })

  it('keeps the extension of a long valid name so it is still recognised', async () => {
    const check = await validateUpload(file(bytes('%PDF-1.4'), `${'term report '.repeat(20)}.pdf`, 'application/pdf'), documents)
    expect(check.ok).toBe(true)
    expect(check.ok && check.file.name.endsWith('.pdf')).toBe(true)
    expect(check.ok && Array.from(check.file.name).length).toBe(150)
  })

  it('refuses an empty file', async () => {
    expect(await validateUpload(file(new Uint8Array(), 'a.pdf', 'application/pdf'), documents)).toEqual({
      ok: false,
      reason: 'This file is empty. Choose a valid file.',
    })
  })

  it('strips a right-to-left override before judging the extension', async () => {
    // The override sits inside the extension, so only the name with it removed ends in .pdf
    const split = await validateUpload(file(bytes('%PDF-1.4'), 'invoice.p\u202Edf', 'application/pdf'), documents)
    expect(split.ok && split.file.name).toBe('invoice.pdf')

    // Shown as "invoiceexe.pdf", but the real name ends in .exe and the cleaned name says so
    const disguised = await validateUpload(file(bytes('%PDF-1.4'), 'invoice\u202Efdp.exe', 'application/pdf'), documents)
    expect(disguised).toEqual({ ok: false, reason: expect.stringMatching(/^Unsupported file format/) })
    expect(cleanUploadName('invoice\u202Efdp.exe')).toBe('invoicefdp.exe')
  })

  it('returns the file under its cleaned name', async () => {
    const check = await validateUpload(file(bytes('%PDF-1.4'), 'term\u2066 1\u2069\u0007.pdf', 'application/pdf'), documents)
    expect(check.ok && check.file.name).toBe('term 1.pdf')
  })
})

describe('cleanUploadName', () => {
  it('removes bidirectional controls, control characters and path separators', () => {
    expect(cleanUploadName('a\u202Ab\u202Dc\u2068d\u0000e/f.pdf')).toBe('abcde-f.pdf')
    expect(cleanUploadName('\u202E')).toBe('upload')
  })
})

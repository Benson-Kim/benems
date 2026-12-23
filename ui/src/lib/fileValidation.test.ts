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

  it('refuses an empty file', async () => {
    expect(await validateUpload(file(new Uint8Array(), 'a.pdf', 'application/pdf'), documents)).toEqual({
      ok: false,
      reason: 'This file is empty. Choose a valid file.',
    })
  })

  it('strips a right-to-left override so a disguised executable is judged by its real extension', async () => {
    const disguised = file(bytes('%PDF-1.4'), 'invoice\u202Efdp.exe', 'application/pdf')
    expect((await validateUpload(disguised, documents)).ok).toBe(false)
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

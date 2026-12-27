import { describe, expect, it } from 'vitest'
import { jpeg } from '../workers/testing'
import { join, utf8 } from './bytes'
import { identify, inspect } from './fileInspection'

const pdf = (inside = '', end = '%%EOF\n') => utf8(`%PDF-1.7\n${inside}\n${end}`)
const pngChunk = (name: string, body: Uint8Array) => join(Uint8Array.of(0, 0, 0, body.length), utf8(name), body, new Uint8Array(4))
const png = (after = new Uint8Array()) =>
  join(Uint8Array.of(0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a), pngChunk('IHDR', new Uint8Array(13)), pngChunk('IEND', new Uint8Array()), after)
const webp = () => join(utf8('RIFF'), Uint8Array.of(12, 0, 0, 0), utf8('WEBPVP8 '), new Uint8Array(4))
const ZIP_END = join(utf8('PK\x05\x06'), new Uint8Array(18))

describe('what a decrypted file may be', () => {
  it('knows the four kinds by their bytes', () => {
    expect([png(), jpeg(), webp(), pdf()].map(inspect)).toEqual(['image/png', 'image/jpeg', 'image/webp', 'application/pdf'].map((type) => ({ safe: true, type })))
    expect(identify(utf8('<svg xmlns="http://www.w3.org/2000/svg"/>'))).toBeNull()
  })

  it.each([
    ['short names among compressed bytes', pdf('stream\n\x81/JS\x9a /AA\x02 /XFA!\nendstream')],
    ['a page to start at', pdf('<< /OpenAction [3 0 R /XYZ null null 0] >>')],
    ['an action that goes to a page', pdf('5 0 obj << /S /GoTo /D [3 0 R /Fit] >> endobj << /OpenAction 5 0 R >>')],
  ])('takes a PDF with %s', (_name, bytes) => {
    expect(inspect(bytes)).toEqual({ safe: true, type: 'application/pdf' })
  })

  it.each([
    ['a PDF with a short script', pdf('<< /S /Named /JS (x) >>')],
    ['a PDF that acts on its own later', pdf('<< /AA << /O 4 0 R >> >>')],
    ['a PDF that opens something else', pdf('5 0 obj << /S /URI /URI (x) >> endobj << /OpenAction 5 0 R >>')],
    ['a vector picture', utf8('<svg onload="x()"></svg>')],
    ['a page', utf8('<!doctype html><p>')],
    ['a picture followed by an archive', png(ZIP_END)],
    ['a picture with an archive inside', jpeg(ZIP_END)],
    ['a picture that is also a page', jpeg(utf8('<script>x()</script>'))],
    ['a PDF followed by an archive', join(pdf(), ZIP_END)],
    ['a PDF with an archive inside', pdf('PK\x05\x06')],
    ['a PDF that is also a page', pdf('<html><body>')],
    ['a PDF that runs something', pdf('<< /OpenAction << /S /JavaScript >> >>')],
    ['a PDF that hides what it runs', pdf('<< /J#61vaScript 1 0 R >>')],
    ['a PDF with a file in it', pdf('<< /EmbeddedFiles 3 0 R >>')],
    ['a PDF without an end', pdf('', '')],
    ['nothing', new Uint8Array()],
  ])('refuses %s', (_name, bytes) => {
    expect(inspect(bytes).safe).toBe(false)
  })
})

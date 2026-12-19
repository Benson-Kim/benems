import { describe, expect, it } from 'vitest'
import { toCsv } from './csv'

describe('toCsv', () => {
  it('writes the header and rows with CRLF line endings', () => {
    expect(toCsv({ header: ['Name', 'Count'], rows: [['Asha', 3], ['Baraka', 0]] })).toBe(
      'Name,Count\r\nAsha,3\r\nBaraka,0',
    )
  })

  it('leaves an unknown value blank, never 0', () => {
    expect(toCsv({ header: ['Score'], rows: [[null]] })).toBe('Score\r\n')
  })

  it.each(['=SUM(A1:A2)', '+254700000000', '-1', '@cmd', '\tx', '\rx'])(
    'neutralises a cell that a spreadsheet would run as a formula: %j',
    (value) => {
      const [, cell] = toCsv({ header: ['Value'], rows: [[value]] }).split('\r\n', 2)
      expect(cell.replace(/^"/, '').startsWith("'")).toBe(true)
    },
  )

  it('keeps negative numbers as numbers', () => {
    expect(toCsv({ header: ['Delta'], rows: [[-1]] })).toBe('Delta\r\n-1')
  })

  it('quotes commas, quotes and line breaks', () => {
    expect(toCsv({ header: ['Note'], rows: [['a, "b"\nc']] })).toBe('Note\r\n"a, ""b""\nc"')
  })
})

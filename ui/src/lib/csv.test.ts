import { describe, expect, it } from 'vitest'
import { neutralizeFormula, toCsv } from './csv'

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

describe('neutralizeFormula', () => {
  it('drops NUL bytes so a formula cannot hide behind them', () => {
    expect(neutralizeFormula('\u0000=SUM(A1)')).toBe("'=SUM(A1)")
    expect(neutralizeFormula('ab\u0000c')).toBe('abc')
  })

  it('looks past a leading byte order mark and control characters', () => {
    expect(neutralizeFormula('\uFEFF=1+1')).toBe("'\uFEFF=1+1")
    expect(neutralizeFormula('\u0001\u0002@cmd')).toBe("'@cmd")
  })

  it('neutralises a formula starter after every line break inside a cell', () => {
    expect(neutralizeFormula('note\n=HYPERLINK("x")')).toBe(`note\n'=HYPERLINK("x")`)
    expect(neutralizeFormula('a\r\n  +1\rb')).toBe("a\r\n'  +1\rb")
  })

  it('leaves ordinary text and inner signs alone', () => {
    expect(neutralizeFormula('Grace Wanjiru')).toBe('Grace Wanjiru')
    expect(neutralizeFormula('score 5-3 = win')).toBe('score 5-3 = win')
  })

  it('quotes a separator other regions use, so it cannot start a new cell', () => {
    expect(toCsv({ header: ['Note'], rows: [['ok;=1+1']] })).toBe(`Note\r\n"ok;=1+1"`)
  })

  it('quotes a multiline cell after neutralising it', () => {
    expect(toCsv({ header: ['Note'], rows: [['ok\n-2']] })).toBe(`Note\r\n"ok\n'-2"`)
  })
})
